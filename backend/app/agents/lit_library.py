"""Built-in project literature library with page-aware retrieval and provenance checks."""
from __future__ import annotations

import inspect
import io
import ipaddress
import json
import re
import uuid
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import urlparse

import httpx

from .. import storage
from ..config import load_config
from . import fulltext, literature, privacy
from .llm_client import complete_chat

DEFAULT_MATRIX_COLUMNS = [
    "研究体系/对象",
    "核心方法/模型",
    "表征/数据集",
    "关键性能指标",
    "主要局限性",
]
MODEL_REQUIRED_MSG = "自动抽取多文献结构化对比矩阵需要配置可用大模型，请在「设置 → 模型配置」中配置后重试。当前仍可自由浏览文献库、全文检索与查看原文页码。"
MAX_PDF_BYTES = 64 * 1024 * 1024


def _clean_text(value: Any) -> str:
    return " ".join(str(value or "").split())


def _doi_from_text(value: str) -> str:
    match = re.search(r"10\.\d{4,9}/[-._;()/:A-Z0-9]+", value, flags=re.I)
    return match.group(0).rstrip(".,;:)]") if match else ""


def _year_from_text(value: str) -> int | None:
    match = re.search(r"\b(?:19|20)\d{2}\b", value)
    return int(match.group(0)) if match else None


def _metadata_value(metadata: Any, name: str) -> str:
    if not metadata:
        return ""
    if isinstance(metadata, dict):
        return _clean_text(metadata.get(name) or metadata.get(name.title()) or "")
    return _clean_text(getattr(metadata, name, ""))


def _extract_pdf_pages(raw: bytes) -> tuple[list[dict[str, Any]], dict[str, str]]:
    errors: list[str] = []
    try:
        import fitz

        document = fitz.open(stream=raw, filetype="pdf")
        metadata = document.metadata or {}
        pages = [
            {"page_number": index + 1, "text": page.get_text("text") or ""}
            for index, page in enumerate(document)
        ]
        document.close()
        return pages, {key: _metadata_value(metadata, key) for key in ("title", "author", "subject", "keywords")}
    except Exception as exc:
        errors.append(type(exc).__name__)
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(raw))
        metadata = reader.metadata
        pages = [
            {"page_number": index + 1, "text": page.extract_text() or ""}
            for index, page in enumerate(reader.pages)
        ]
        return pages, {key: _metadata_value(metadata, key) for key in ("title", "author", "subject", "keywords")}
    except Exception as exc:
        errors.append(type(exc).__name__)
    raise ValueError(f"PDF 文本解析失败（{', '.join(errors) or '未知错误'}）。")


def _derive_pdf_metadata(pages: list[dict[str, Any]], metadata: dict[str, str], supplied: dict[str, Any] | None) -> dict[str, Any]:
    supplied = supplied or {}
    first_text = "\n".join(str(page.get("text") or "") for page in pages[:2])
    title = _clean_text(supplied.get("title") or metadata.get("title") or "")
    if not title:
        title = next((_clean_text(line) for line in first_text.splitlines() if _clean_text(line)), "未命名文献")[:1000]
    abstract = _clean_text(supplied.get("abstract") or "")
    doi = str(supplied.get("doi") or _doi_from_text(first_text)).strip()
    year = supplied.get("year") or _year_from_text(first_text)
    authors = supplied.get("authors") or ([metadata.get("author")] if metadata.get("author") else [])
    return {
        "title": title,
        "authors": authors,
        "year": int(year) if year else None,
        "journal": str(supplied.get("journal") or ""),
        "doi": doi,
        "abstract": abstract,
        "bibtex_key": str(supplied.get("bibtex_key") or ""),
        "tags": supplied.get("tags") or [],
    }


def _section_for_text(text: str) -> str:
    lowered = text.casefold()
    for name, markers in (
        ("Abstract", ("abstract", "摘要")),
        ("Introduction", ("introduction", "引言", "背景")),
        ("Methods", ("experimental", "methods", "methodology", "实验", "方法")),
        ("Results", ("results", "结果")),
        ("Discussion", ("discussion", "讨论")),
        ("Conclusion", ("conclusion", "结论")),
    ):
        if any(re.search(rf"(?:^|\s){re.escape(marker)}(?:\s|$)", lowered) for marker in markers):
            return name
    return ""


def _split_page(page_number: int, text: str, chunk_size: int = 900, overlap: int = 140) -> list[dict[str, Any]]:
    normalized = str(text or "").replace("\r\n", "\n").strip()
    if not normalized:
        return []
    chunks: list[dict[str, Any]] = []
    start = 0
    chunk_index = 0
    while start < len(normalized):
        end = min(len(normalized), start + chunk_size)
        if end < len(normalized):
            boundary = normalized.rfind("\n", start + chunk_size // 2, end)
            if boundary > start + 200:
                end = boundary
        part = normalized[start:end].strip()
        if part:
            chunks.append({
                "page_number": page_number,
                "chunk_index": chunk_index,
                "section": _section_for_text(part),
                "source_scope": "fulltext",
                "text": part,
                "char_start": start,
                "char_end": end,
            })
            chunk_index += 1
        if end >= len(normalized):
            break
        start = max(start + 1, end - overlap)
    return chunks


def _build_chunks(pages: list[dict[str, Any]], abstract: str = "") -> list[dict[str, Any]]:
    chunks: list[dict[str, Any]] = []
    for page in pages:
        chunks.extend(_split_page(int(page["page_number"]), str(page.get("text") or "")))
    if abstract.strip():
        chunks.append({
            "page_number": 0,
            "chunk_index": 0,
            "section": "Abstract",
            "source_scope": "abstract",
            "text": _clean_text(abstract),
            "char_start": 0,
            "char_end": len(abstract),
        })
    return chunks


def _project_root(project_id: str) -> Path:
    project = storage.get_project(project_id)
    if not project:
        raise ValueError("找不到这个科研项目。")
    root = Path(project["cwd"]).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _safe_download_url(url: str) -> str:
    parsed = urlparse(str(url or "").strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("全文下载地址必须是无凭据的 HTTP(S) 地址。")
    hostname = parsed.hostname.casefold()
    if hostname in {"localhost", "localhost.localdomain"} or hostname.endswith(".local"):
        raise ValueError("已拦截本地或内网全文地址，避免 SSRF。")
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        address = None
    if address and (address.is_private or address.is_loopback or address.is_link_local or address.is_reserved):
        raise ValueError("已拦截本地或内网全文地址，避免 SSRF。")
    privacy.check_endpoint_allowed(str(url), load_config().privacy, model_name="literature-pdf")
    return str(url)


async def _download_pdf(url: str) -> bytes:
    safe_url = _safe_download_url(url)
    preferred = getattr(fulltext, "download_academic_pdf", None)
    if callable(preferred):
        result = preferred(safe_url)
        if inspect.isawaitable(result):
            result = await result
        if isinstance(result, dict):
            result = result.get("content") or result.get("bytes") or result.get("raw")
        if isinstance(result, tuple):
            result = result[0]
        if isinstance(result, bytes) and result.startswith(b"%PDF-"):
            return result[:MAX_PDF_BYTES]
        raise ValueError("全文接口返回的内容不是合法 PDF。")
    data = bytearray()
    async with httpx.AsyncClient(timeout=25.0, follow_redirects=True) as client:
        response = await client.get(safe_url, headers={"Accept": "application/pdf,application/octet-stream"})
        _safe_download_url(str(response.url))
        response.raise_for_status()
        async for block in response.aiter_bytes(1024 * 1024):
            data.extend(block)
            if len(data) > MAX_PDF_BYTES:
                raise ValueError("PDF 超过 64 MB 大小限制。")
    raw = bytes(data)
    if not raw.startswith(b"%PDF-"):
        raise ValueError("下载内容不是合法 PDF，已拒绝写入文献库。")
    return raw


async def ingest_local_pdf(project_id: str, raw: bytes, filename: str = "paper.pdf", metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    if not raw.startswith(b"%PDF-"):
        raise ValueError("上传文件不是合法 PDF（缺少 %PDF- 文件头）。")
    if len(raw) > MAX_PDF_BYTES:
        raise ValueError("PDF 超过 64 MB 大小限制。")
    pages, pdf_metadata = _extract_pdf_pages(raw)
    paper_metadata = _derive_pdf_metadata(pages, pdf_metadata, metadata)
    paper_metadata.update({"source_type": str((metadata or {}).get("source_type") or "upload")})
    paper = storage.upsert_project_paper(project_id, paper_metadata)
    root = _project_root(project_id)
    pdf_dir = root / "library_pdfs"
    pdf_dir.mkdir(parents=True, exist_ok=True)
    safe_name = Path(filename or "paper.pdf").name
    if not safe_name.casefold().endswith(".pdf"):
        safe_name += ".pdf"
    target = pdf_dir / f"{paper['id']}_{safe_name[:120]}"
    target.write_bytes(raw)
    storage.update_project_paper(
        project_id,
        paper["id"],
        local_pdf_path=str(target),
        page_count=len(pages),
        fulltext_status="indexed",
    )
    chunks = _build_chunks(pages, paper_metadata.get("abstract", ""))
    stored_chunks = storage.replace_paper_chunks(project_id, paper["id"], chunks)
    final_paper = storage.get_project_paper(project_id, paper["id"])
    return {"ok": True, "paper": final_paper, "chunks": stored_chunks, "page_count": len(pages), "chunk_count": len(stored_chunks)}


async def fetch_fulltext(project_id: str, paper_id: str) -> dict[str, Any]:
    paper = storage.get_project_paper(project_id, paper_id)
    if not paper:
        raise ValueError("找不到该项目文献。")
    local_path = Path(str(paper.get("local_pdf_path") or ""))
    if local_path.is_file():
        return await ingest_local_pdf(project_id, local_path.read_bytes(), local_path.name, paper)
    url = str(paper.get("oa_pdf_url") or "").strip()
    if not url:
        storage.update_project_paper(project_id, paper_id, fulltext_status="failed")
        raise ValueError("该文献没有可用的开放获取 PDF 地址。")
    try:
        raw = await _download_pdf(url)
        return await ingest_local_pdf(project_id, raw, f"{paper_id}.pdf", {**paper, "source_type": paper.get("source_type") or "search"})
    except Exception:
        storage.update_project_paper(project_id, paper_id, fulltext_status="failed")
        raise


async def collect_to_library(project_id: str, executor: Any, request: dict[str, Any]) -> dict[str, Any]:
    query = _clean_text(request.get("query"))
    if not query:
        raise ValueError("请输入文献检索需求。")
    config = load_config()
    if config.privacy.mode == "local_only":
        warning_text = "纯本地隐私模式已拦截外部文献检索；可上传本地 PDF 到项目文献库。"
        return {
            "ok": False,
            "query": query,
            "papers": [],
            "stored": [],
            "fetched": [],
            "added": 0,
            "updated": 0,
            "pdfs_indexed": 0,
            "library_count": len(storage.list_project_papers(project_id, limit=500)),
            "counts": {},
            "errors": {},
            "privacy_blocked": True,
            "warning": warning_text,
            "warnings": [warning_text],
        }
    result = await literature.search(executor, {
        "query": query,
        "sources": request.get("sources") or list(literature.SOURCES),
        "limit": request.get("limit") or 8,
        "from_year": request.get("from_year"),
    })
    existing_ids = {paper["id"] for paper in storage.list_project_papers(project_id, limit=500)}
    stored: list[dict[str, Any]] = []
    added = 0
    updated = 0
    for item in result.get("papers") or []:
        saved = storage.upsert_project_paper(
            project_id,
            {**item, "source_type": "search", "journal": item.get("journal") or item.get("venue", "")},
        )
        stored.append(saved)
        if saved["id"] in existing_ids:
            updated += 1
        else:
            added += 1
            existing_ids.add(saved["id"])
    fetched: list[dict[str, Any]] = []
    pdfs_indexed = 0
    if bool(request.get("auto_fetch_pdf")):
        raw_max_pdfs = request.get("max_pdfs")
        max_pdfs = max(0, min(20, int(6 if raw_max_pdfs is None else raw_max_pdfs)))
        for paper in stored:
            if len(fetched) >= max_pdfs:
                break
            if not paper.get("oa_pdf_url"):
                continue
            try:
                ingested = await fetch_fulltext(project_id, paper["id"])
                fetched.append(ingested)
                ingested_paper = ingested.get("paper") or {}
                if ingested_paper.get("fulltext_status") == "indexed" or int(ingested.get("page_count") or 0) > 0:
                    pdfs_indexed += 1
            except Exception as exc:
                fetched.append({"paper_id": paper["id"], "status": "failed", "error": str(exc)[:200]})
    warnings: list[str] = []
    for item in result.get("warnings") or []:
        text = _clean_text(item)
        if text and text not in warnings:
            warnings.append(text)
    warning_text = _clean_text(result.get("warning"))
    if warning_text and warning_text not in warnings:
        warnings.append(warning_text)
    errors = result.get("errors") or {}
    if isinstance(errors, dict):
        for source_name, err_msg in errors.items():
            entry = f"{source_name}: {err_msg}" if err_msg else str(source_name)
            if entry and entry not in warnings:
                warnings.append(entry)
    elif isinstance(errors, list):
        for err_msg in errors:
            entry = _clean_text(err_msg)
            if entry and entry not in warnings:
                warnings.append(entry)
    privacy_blocked = bool(result.get("privacy_blocked"))
    return {
        **result,
        "ok": not privacy_blocked,
        "privacy_blocked": privacy_blocked,
        "warning": warning_text,
        "warnings": warnings,
        "stored": stored,
        "added": added,
        "updated": updated,
        "fetched": fetched,
        "pdfs_indexed": pdfs_indexed,
        "library_count": len(storage.list_project_papers(project_id, limit=500)),
    }


async def import_from_zotero(project_id: str) -> dict[str, Any]:
    endpoint = "http://127.0.0.1:23119/api/users/0/items"
    try:
        async with httpx.AsyncClient(timeout=2.5) as client:
            response = await client.get(endpoint, params={"format": "json", "limit": 100})
            response.raise_for_status()
            payload = response.json()
    except Exception:
        message = "未检测到本机 Zotero；可直接使用软件自带项目文献库。"
        return {
            "ok": False,
            "zotero_reachable": False,
            "imported": 0,
            "papers": [],
            "message": message,
            "error": message,
        }
    items = payload.get("data", payload) if isinstance(payload, dict) else payload
    imported: list[dict[str, Any]] = []
    for item in items if isinstance(items, list) else []:
        data = item.get("data", item) if isinstance(item, dict) else {}
        if not isinstance(data, dict) or data.get("itemType") in {"attachment", "note"}:
            continue
        authors = [
            _clean_text(" ".join(filter(None, (creator.get("firstName"), creator.get("lastName"), creator.get("name")))))
            for creator in data.get("creators") or [] if isinstance(creator, dict)
        ]
        imported.append(storage.upsert_project_paper(project_id, {
            "title": data.get("title"),
            "authors": authors,
            "year": _year_from_text(str(data.get("date") or "")),
            "journal": data.get("publicationTitle") or data.get("proceedingsTitle") or "",
            "doi": data.get("DOI") or "",
            "abstract": data.get("abstractNote") or "",
            "bibtex_key": data.get("key") or "",
            "source_type": "zotero",
            "fulltext_status": "abstract_only" if data.get("abstractNote") else "none",
        }))
    message = "已只读导入 Zotero 题录，未写入 Zotero 数据库。"
    return {
        "ok": True,
        "zotero_reachable": True,
        "imported": len(imported),
        "papers": imported,
        "message": message,
        "error": "",
    }


def _normalise_quote(value: Any) -> str:
    text = _clean_text(value).casefold()
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", text)


def verify_cell_provenance(project_id: str, paper_id: str, cell: dict[str, Any] | None) -> dict[str, Any]:
    result = dict(cell or {})
    quote = _clean_text(result.get("exact_quote"))
    result.setdefault("value", "")
    result["exact_quote"] = quote
    result["quote_verified"] = False
    result["match_score"] = 0.0
    result["source_scope"] = "unverified"
    result["page_number"] = None
    if not quote:
        return result
    quote_key = _normalise_quote(quote)
    if not quote_key:
        return result
    best: tuple[float, dict[str, Any]] | None = None
    for chunk in storage.list_paper_chunks(project_id, paper_id):
        text_key = _normalise_quote(chunk.get("text"))
        if quote_key in text_key:
            score = 1.0
        else:
            quote_tokens = set(re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]", quote.casefold()))
            text_tokens = set(re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]", str(chunk.get("text") or "").casefold()))
            score = len(quote_tokens & text_tokens) / max(1, len(quote_tokens))
        if score >= 0.72 and (best is None or score > best[0] or (score == best[0] and chunk.get("source_scope") == "fulltext")):
            best = (score, chunk)
    if best:
        score, chunk = best
        result.update({
            "page_number": int(chunk.get("page_number") or 0),
            "match_score": round(float(score), 4),
            "quote_verified": True,
            "source_scope": str(chunk.get("source_scope") or "unverified"),
        })
    return result


async def _invoke_llm(llm_fn: Callable[[str], Any], prompt: str) -> str:
    response = llm_fn(prompt)
    if inspect.isawaitable(response):
        response = await response
    if isinstance(response, dict):
        response = response.get("text") or response.get("content") or response
    return str(response or "").strip()


async def _configured_llm(project_id: str, prompt: str) -> str | None:
    config = load_config()
    model = config.chat
    if not str(model.api_key or "").strip() and not privacy.is_local_url(model.base_url):
        return None
    try:
        response = await complete_chat(
            cfg=model,
            messages=[
                {"role": "system", "content": "你是严谨的科研文献证据助手，只能引用提供的原文分块。"},
                {"role": "user", "content": prompt},
            ],
            max_tokens=4000,
            stream=False,
            usage_purpose="literature_library",
            usage_project_id=project_id,
        )
        return response.text.strip()
    except Exception:
        return None


def _parse_json_response(text: str, fallback: Any) -> Any:
    try:
        return json.loads(text)
    except (TypeError, ValueError):
        match = re.search(r"```(?:json)?\s*([\s\S]*?)\s*```", text, flags=re.I)
        if match:
            try:
                return json.loads(match.group(1))
            except (TypeError, ValueError):
                pass
    return fallback


def _build_query_hits(project_id: str, chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    paper_cache: dict[str, dict[str, Any] | None] = {}
    hits: list[dict[str, Any]] = []
    for chunk in chunks:
        paper_id = str(chunk.get("paper_id") or "")
        if paper_id not in paper_cache:
            paper_cache[paper_id] = storage.get_project_paper(project_id, paper_id) if paper_id else None
        paper = paper_cache.get(paper_id) or {}
        evidence = _clean_text(chunk.get("evidence"))
        raw_text = str(chunk.get("text") or "")
        quote = evidence or raw_text[:320]
        rcs_summary = _clean_text(chunk.get("rcs_summary") or chunk.get("summary"))
        hits.append({
            "paper_id": paper_id,
            "title": str(paper.get("title") or "未命名文献"),
            "year": paper.get("year"),
            "doi": str(paper.get("doi") or ""),
            "page_number": int(chunk.get("page_number") or 0),
            "section": str(chunk.get("section") or ""),
            "quote": quote,
            "score": float(chunk.get("score") or 0.0),
            "rcs_score": chunk.get("rcs_score"),
            "rcs_summary": rcs_summary,
            "source_scope": str(chunk.get("source_scope") or "fulltext"),
        })
    return hits


def enrich_matrix(
    project_id: str,
    matrix: dict[str, Any],
    papers_by_id: dict[str, dict[str, Any]] | None = None,
) -> dict[str, Any]:
    cache: dict[str, dict[str, Any] | None] = dict(papers_by_id or {})
    enriched_rows: list[dict[str, Any]] = []
    for row in matrix.get("rows") or []:
        if not isinstance(row, dict):
            continue
        paper_id = str(row.get("paper_id") or "")
        if paper_id not in cache:
            cache[paper_id] = storage.get_project_paper(project_id, paper_id) if paper_id else None
        paper = cache.get(paper_id) or {}
        enriched_rows.append({
            **row,
            "paper_id": paper_id,
            "title": str(row.get("title") or paper.get("title") or "未命名文献"),
            "year": row.get("year") if row.get("year") is not None else paper.get("year"),
            "doi": str(row.get("doi") or paper.get("doi") or ""),
            "fulltext_status": str(row.get("fulltext_status") or paper.get("fulltext_status") or "none"),
            "cells": row.get("cells") if isinstance(row.get("cells"), dict) else {},
        })
    extraction_mode = str(matrix.get("extraction_mode") or "")
    requires_model = bool(matrix.get("requires_model")) or extraction_mode == "requires_model"
    enriched = {
        **matrix,
        "rows": enriched_rows,
        "requires_model": requires_model,
    }
    if requires_model:
        enriched["model_error"] = str(matrix.get("model_error") or MODEL_REQUIRED_MSG)
    return enriched


async def query_library(project_id: str, query: str, limit: int = 20, paper_ids: list[str] | None = None, use_rcs: bool = True, llm_fn: Callable[[str], Any] | None = None) -> dict[str, Any]:
    chunks = storage.search_paper_chunks(project_id, query, limit=limit, paper_ids=paper_ids)
    for chunk in chunks:
        chunk["citation"] = f"[{chunk['paper_id']}, p.{chunk['page_number']}]" if chunk["page_number"] else f"[{chunk['paper_id']}, abstract]"
    if not chunks:
        return {
            "ok": True,
            "query": query,
            "mode": "bm25_only",
            "chunks": [],
            "hits": [],
            "answer": "",
            "synthesis": "",
            "warning": "未在项目文献库中找到匹配原文分块。",
            "requires_model": False,
        }
    active_llm = llm_fn
    if use_rcs and active_llm is None:
        active_llm = (lambda prompt: _configured_llm(project_id, prompt))
    if not use_rcs or active_llm is None:
        answer = "\n".join(f"{chunk['citation']} {chunk['text']}" for chunk in chunks)
        return {
            "ok": True,
            "query": query,
            "mode": "bm25_only",
            "chunks": chunks,
            "hits": _build_query_hits(project_id, chunks),
            "answer": answer,
            "synthesis": answer,
            "warning": "当前为 BM25 原文检索；未调用语义模型，不对文献做未经验证的综合推断。",
            "requires_model": False,
        }
    prompt = "\n".join([
        "请对以下项目文献原文分块做 RCS 相关性重排。只能使用给出的 chunk_id、原文和页码。",
        f"研究问题：{query}",
        "请返回 JSON：{\"answer\": \"带 [PaperID, p.N] 角标的证据摘要\", \"scores\": [{\"chunk_id\": \"...\", \"score\": 0-10, \"evidence\": \"原文短摘\"}]}",
        *[f"chunk_id={chunk['id']} paper_id={chunk['paper_id']} page={chunk['page_number']} text={chunk['text']}" for chunk in chunks],
    ])
    raw_response = await _invoke_llm(active_llm, prompt)
    if not raw_response:
        answer = "\n".join(f"{chunk['citation']} {chunk['text']}" for chunk in chunks)
        return {
            "ok": True,
            "query": query,
            "mode": "bm25_only",
            "chunks": chunks,
            "hits": _build_query_hits(project_id, chunks),
            "answer": answer,
            "synthesis": answer,
            "warning": "语义模型不可用，已降级为 BM25 原文检索。",
            "requires_model": False,
        }
    parsed = _parse_json_response(raw_response, {})
    if isinstance(parsed, dict):
        scores = parsed.get("scores") or parsed.get("ranked_chunks") or []
        answer = str(parsed.get("answer") or "").strip()
    else:
        scores = []
        answer = raw_response
    score_by_id = {str(item.get("chunk_id")): item for item in scores if isinstance(item, dict) and item.get("chunk_id")}
    for chunk in chunks:
        item = score_by_id.get(chunk["id"])
        if item:
            try:
                chunk["rcs_score"] = max(0.0, min(10.0, float(item.get("score", 0))))
            except (TypeError, ValueError):
                chunk["rcs_score"] = 0.0
            chunk["evidence"] = _clean_text(item.get("evidence"))
            chunk["rcs_summary"] = _clean_text(item.get("rcs_summary") or item.get("summary"))
        else:
            chunk["rcs_score"] = 0.0
            chunk["rcs_summary"] = ""
    chunks.sort(key=lambda item: (item.get("rcs_score", 0.0), item.get("score", 0.0)), reverse=True)
    if not answer:
        answer = "\n".join(f"{chunk['citation']} {chunk.get('evidence') or chunk['text']}" for chunk in chunks)
    if not re.search(r"\[[^\]]+,\s*(?:p\.\d+|abstract)\]", answer):
        answer += "\n" + "\n".join(f"{chunk['citation']} {chunk.get('evidence') or chunk['text']}" for chunk in chunks[:3])
    return {
        "ok": True,
        "query": query,
        "mode": "rcs",
        "chunks": chunks,
        "hits": _build_query_hits(project_id, chunks),
        "answer": answer,
        "synthesis": answer,
        "warning": "",
        "requires_model": False,
    }


async def generate_matrix(project_id: str, paper_ids: list[str] | None = None, title: str = "文献对比矩阵", columns: list[str] | None = None, llm_fn: Callable[[str], Any] | None = None) -> dict[str, Any]:
    selected = [storage.get_project_paper(project_id, paper_id) for paper_id in paper_ids or []]
    papers = [paper for paper in selected if paper]
    if not papers:
        papers = storage.list_project_papers(project_id, limit=100)
    papers_by_id = {paper["id"]: paper for paper in papers}
    matrix_columns = [str(column).strip() for column in (columns or DEFAULT_MATRIX_COLUMNS) if str(column).strip()][:12] or list(DEFAULT_MATRIX_COLUMNS)
    active_llm = llm_fn
    if active_llm is None:
        active_llm = lambda prompt: _configured_llm(project_id, prompt)
    prompt = "\n".join([
        "请基于提供的论文原文分块生成 Elicit 式文献对比矩阵。严禁凭标题补写；每个单元格必须包含 value、page_number、exact_quote。",
        "请只返回 JSON：{\"rows\": [{\"paper_id\": \"...\", \"cells\": {\"列名\": {\"value\": \"...\", \"page_number\": 2, \"exact_quote\": \"...\"}}}]}。",
        f"列：{json.dumps(matrix_columns, ensure_ascii=False)}",
        *[
            f"paper_id={paper['id']} title={paper['title']} abstract={paper.get('abstract','')} chunks="
            + json.dumps(storage.list_paper_chunks(project_id, paper["id"]), ensure_ascii=False)
            for paper in papers
        ],
    ])
    raw_response = await _invoke_llm(active_llm, prompt)
    if not raw_response:
        matrix = storage.save_literature_matrix(project_id, title, matrix_columns, [], {"total": 0, "verified": 0, "unverified": 0}, "requires_model")
        matrix = enrich_matrix(project_id, {**matrix, "requires_model": True, "model_error": MODEL_REQUIRED_MSG}, papers_by_id)
        return {
            "ok": False,
            "matrix": matrix,
            "papers": papers,
            "extraction_mode": "requires_model",
            "requires_model": True,
            "model_error": MODEL_REQUIRED_MSG,
        }
    parsed = _parse_json_response(raw_response, {})
    raw_rows = parsed.get("rows", []) if isinstance(parsed, dict) else parsed if isinstance(parsed, list) else []
    verified_rows: list[dict[str, Any]] = []
    total = verified = fulltext_count = abstract_count = 0
    for raw_row in raw_rows:
        if not isinstance(raw_row, dict):
            continue
        paper_id = str(raw_row.get("paper_id") or raw_row.get("id") or "")
        if paper_id not in papers_by_id:
            continue
        source_cells = raw_row.get("cells") if isinstance(raw_row.get("cells"), dict) else raw_row
        cells: dict[str, Any] = {}
        for column in matrix_columns:
            cell = source_cells.get(column, {}) if isinstance(source_cells, dict) else {}
            if isinstance(cell, str):
                cell = {"value": cell}
            verified_cell = verify_cell_provenance(project_id, paper_id, cell if isinstance(cell, dict) else {})
            cells[column] = verified_cell
            total += 1
            if verified_cell["quote_verified"]:
                verified += 1
                if verified_cell["source_scope"] == "fulltext":
                    fulltext_count += 1
                elif verified_cell["source_scope"] == "abstract":
                    abstract_count += 1
        paper_meta = papers_by_id[paper_id]
        verified_rows.append({
            "paper_id": paper_id,
            "title": str(paper_meta.get("title") or "未命名文献"),
            "year": paper_meta.get("year"),
            "doi": str(paper_meta.get("doi") or ""),
            "fulltext_status": str(paper_meta.get("fulltext_status") or "none"),
            "cells": cells,
        })
    summary = {"total": total, "verified": verified, "unverified": total - verified, "fulltext": fulltext_count, "abstract": abstract_count}
    matrix = storage.save_literature_matrix(project_id, title, matrix_columns, verified_rows, summary, "rcs_verified")
    matrix = enrich_matrix(project_id, matrix, papers_by_id)
    return {
        "ok": True,
        "matrix": matrix,
        "papers": papers,
        "extraction_mode": "rcs_verified",
        "requires_model": False,
        "verification_summary": summary,
    }


def export_bibtex(project_id: str) -> str:
    entries: list[str] = []
    for paper in storage.list_project_papers(project_id, limit=500):
        authors = paper.get("authors") or []
        author_text = " and ".join(str(author) for author in authors if author) or "Unknown"
        first_author = re.sub(r"[^A-Za-z0-9]", "", str(authors[0] if authors else "Paper").split()[-1]) or "Paper"
        key = paper.get("bibtex_key") or f"{first_author}{paper.get('year') or 'nd'}{paper['id'][:6]}"
        fields = [
            ("title", paper.get("title")),
            ("author", author_text),
            ("year", paper.get("year")),
            ("journal", paper.get("journal")),
            ("doi", paper.get("doi")),
            ("abstract", paper.get("abstract")),
        ]
        body = ",\n".join(f"  {name} = {{{str(value).replace('{', '{{').replace('}', '}}')}}}" for name, value in fields if value not in (None, ""))
        entries.append(f"@article{{{key},\n{body}\n}}")
    return "\n\n".join(entries) + ("\n" if entries else "")


def get_pdf_path(project_id: str, paper_id: str) -> Path | None:
    paper = storage.get_project_paper(project_id, paper_id)
    if not paper or not paper.get("local_pdf_path"):
        return None
    root = _project_root(project_id)
    candidate = Path(str(paper["local_pdf_path"])).expanduser().resolve()
    if root != candidate and root not in candidate.parents:
        return None
    return candidate if candidate.is_file() else None
