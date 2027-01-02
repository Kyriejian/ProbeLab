"""Built-in project literature library with page-aware retrieval and provenance checks."""
from __future__ import annotations

import asyncio
import inspect
import io
import ipaddress
import json
import re
import tempfile
import uuid
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import urlparse

import httpx

from .. import storage
from ..config import load_config
from ..db import pdf_citations_jobs
from . import citation_io, fulltext, literature, pdf_struct, privacy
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
PDF_PARSE_TIMEOUT_SEC = 60.0
MATRIX_MAX_CHUNKS_PER_PAPER = 8
MATRIX_MAX_CHARS_PER_PAPER = 6000
MATRIX_MAP_CONCURRENCY = 4


def _clean_text(value: Any) -> str:
    return " ".join(str(value or "").split())


def format_human_citation(
    paper: dict[str, Any] | None,
    page_number: int | None = None,
    source_scope: str = "fulltext",
) -> str:
    """Format a human-readable citation label like [Lin等, 2024, p.2] without exposing hex IDs."""
    authors = [str(a).strip() for a in ((paper or {}).get("authors") or []) if str(a).strip()]
    if authors:
        first = authors[0]
        if re.search(r"[\u4e00-\u9fff]", first):
            base = first[:6]
        elif "," in first:
            base = first.split(",", 1)[0].strip()
        else:
            parts = [p for p in first.split() if p]
            if len(parts) >= 2 and len(parts[-1].rstrip(".")) <= 2 and len(parts[0]) > 1:
                base = parts[0]
            else:
                base = parts[-1] if parts else first
        author_part = f"{base}等" if len(authors) > 1 else base
    else:
        raw_title = _clean_text((paper or {}).get("title") or "")
        author_part = (raw_title[:16].rstrip() + ("…" if len(raw_title) > 16 else "")) or "未命名文献"
    year_val = (paper or {}).get("year")
    year_part = str(year_val) if year_val else "n.d."
    page_int = int(page_number or 0)
    page_part = f"p.{page_int}" if (page_int > 0 and source_scope != "abstract") else "abstract"
    return f"[{author_part}, {year_part}, {page_part}]"


def _human_author_year(paper: dict[str, Any] | None) -> str:
    label = format_human_citation(paper, page_number=None, source_scope="abstract")
    return label.rsplit(",", 1)[0].lstrip("[")


def _sanitize_answer_paper_ids(
    answer: str,
    papers_by_id: dict[str, dict[str, Any]],
    chunks: list[dict[str, Any]] | None = None,
) -> str:
    """Eliminate any bare 16-char hex paper_id or chunk_id leakage from synthesized library answers."""
    text = str(answer or "")
    if not text:
        return text
    for chunk in chunks or []:
        cid = str(chunk.get("id") or "")
        if not cid or cid not in text:
            continue
        paper = papers_by_id.get(str(chunk.get("paper_id") or ""))
        cite = str(chunk.get("citation") or "") or format_human_citation(
            paper, chunk.get("page_number"), str(chunk.get("source_scope") or "fulltext")
        )
        escaped_c = re.escape(cid)
        text = re.sub(rf"\[\s*{escaped_c}(?:\s*,\s*(?:p\.?\s*\d+|abstract))?\s*\]", cite, text, flags=re.I)
        text = re.sub(rf"(?<![A-Za-z0-9]){escaped_c}(?![A-Za-z0-9])", cite, text, flags=re.I)
    if not papers_by_id:
        return text
    for paper_id, paper in papers_by_id.items():
        if not paper_id or paper_id not in text:
            continue
        escaped = re.escape(paper_id)
        # Replace [paper_id, p.N] -> [Author等, Year, p.N]
        text = re.sub(
            rf"\[\s*{escaped}\s*,\s*p\.?\s*(\d+)\s*\]",
            lambda m, p=paper: format_human_citation(p, int(m.group(1)), "fulltext"),
            text,
            flags=re.I,
        )
        # Replace [paper_id, abstract] -> [Author等, Year, abstract]
        text = re.sub(
            rf"\[\s*{escaped}\s*,\s*abstract\s*\]",
            lambda _m, p=paper: format_human_citation(p, None, "abstract"),
            text,
            flags=re.I,
        )
        # Replace [paper_id] -> [Author等, Year]
        short = _human_author_year(paper)
        text = re.sub(rf"\[\s*{escaped}\s*\]", f"[{short}]", text, flags=re.I)
        # Replace any remaining bare paper_id occurrence
        text = re.sub(rf"(?<![A-Za-z0-9]){escaped}(?![A-Za-z0-9])", short, text, flags=re.I)
    return text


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


def _extract_pdf_metadata(raw: bytes) -> dict[str, str]:
    try:
        from pypdf import PdfReader

        reader = PdfReader(io.BytesIO(raw))
        md = reader.metadata
        return {key: _metadata_value(md, key) for key in ("title", "author", "subject", "keywords")}
    except Exception:
        return {"title": "", "author": "", "subject": "", "keywords": ""}


def _extract_pdf_pages(raw: bytes) -> tuple[list[dict[str, Any]], dict[str, str]]:
    errors: list[str] = []
    # Prefer layout-aware two-column parser with normalized block coordinates
    try:
        parsed = pdf_struct.parse_pdf_structured(raw, include_blocks=True)
        parsed_pages = parsed.get("pages") if isinstance(parsed, dict) else None
        if isinstance(parsed_pages, list) and parsed_pages:
            pdf_meta = _extract_pdf_metadata(raw)
            pages_out: list[dict[str, Any]] = []
            for idx, sp in enumerate(parsed_pages, 1):
                raw_blocks = sp.get("blocks") if isinstance(sp.get("blocks"), list) else []
                clean_blocks = [
                    b for b in raw_blocks
                    if isinstance(b, dict) and isinstance(b.get("bbox"), list) and len(b["bbox"]) == 4
                ]
                pages_out.append(
                    {
                        "page_number": int(sp.get("page_number") or idx),
                        "text": str(sp.get("text") or ""),
                        "page_width": float(sp.get("page_width") or 612.0),
                        "page_height": float(sp.get("page_height") or 792.0),
                        "is_two_column": bool(sp.get("is_two_column")),
                        "section": str(sp.get("section") or ""),
                        "blocks": clean_blocks,
                        "coordinate_mode": "pdf_blocks" if clean_blocks else "text_only",
                    }
                )
            return pages_out, pdf_meta
    except Exception as exc:
        errors.append(type(exc).__name__)

    try:
        import fitz

        document = fitz.open(stream=raw, filetype="pdf")
        metadata = document.metadata or {}
        pages = [
            {
                "page_number": index + 1,
                "text": page.get_text("text") or "",
                "page_width": float(page.rect.width or 612.0),
                "page_height": float(page.rect.height or 792.0),
                "is_two_column": False,
                "blocks": [],
                "coordinate_mode": "text_only",
            }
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
        pages = []
        for index, page in enumerate(reader.pages):
            mb = page.mediabox
            pages.append(
                {
                    "page_number": index + 1,
                    "text": page.extract_text() or "",
                    "page_width": float(mb.width or 612.0),
                    "page_height": float(mb.height or 792.0),
                    "is_two_column": False,
                    "blocks": [],
                    "coordinate_mode": "text_only",
                }
            )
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


def _map_blocks_to_spans(normalized_text: str, blocks: list[dict[str, Any]] | None) -> list[tuple[int, int, dict[str, Any]]]:
    """Locate each layout block's character interval inside the normalized page text."""
    if not normalized_text or not blocks:
        return []
    mapped: list[tuple[int, int, dict[str, Any]]] = []
    cursor = 0
    for blk in blocks:
        btxt = str(blk.get("text") or "").replace("\r\n", "\n").strip()
        if not btxt:
            continue
        pos = normalized_text.find(btxt, cursor)
        if pos == -1:
            pos = normalized_text.find(btxt)
        if pos >= 0:
            end_pos = pos + len(btxt)
            cursor = max(cursor, end_pos)
            mapped.append((pos, end_pos, blk))
            continue
        # Fallback: match first non-empty line of the block
        first_ln = next((ln.strip() for ln in btxt.splitlines() if ln.strip()), "")
        if first_ln:
            lpos = normalized_text.find(first_ln, cursor)
            if lpos == -1:
                lpos = normalized_text.find(first_ln)
            if lpos >= 0:
                end_pos = min(len(normalized_text), lpos + len(btxt))
                cursor = max(cursor, lpos + len(first_ln))
                mapped.append((lpos, end_pos, blk))
    return mapped


def _split_page(
    page_number: int,
    text: str,
    chunk_size: int = 900,
    overlap: int = 140,
    blocks: list[dict[str, Any]] | None = None,
) -> list[dict[str, Any]]:
    normalized = str(text or "").replace("\r\n", "\n").strip()
    if not normalized:
        return []
    block_spans = _map_blocks_to_spans(normalized, blocks)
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
            hit_bboxes: list[dict[str, Any]] = []
            for b_start, b_end, blk in block_spans:
                if b_end > start and b_start < end:
                    hit_bboxes.append(
                        {
                            "block_id": str(blk.get("block_id") or ""),
                            "page_number": int(blk.get("page_number") or page_number),
                            "column": str(blk.get("column") or "single"),
                            "section": str(blk.get("section") or ""),
                            "bbox": list(blk.get("bbox") or []),
                        }
                    )
            coord_mode = "pdf_blocks" if hit_bboxes else "text_only"
            chunks.append({
                "id": uuid.uuid4().hex[:16],
                "page_number": page_number,
                "chunk_index": chunk_index,
                "section": _section_for_text(part),
                "source_scope": "fulltext",
                "text": part,
                "char_start": start,
                "char_end": end,
                "bbox_json": json.dumps(hit_bboxes, ensure_ascii=False),
                "coordinate_mode": coord_mode,
            })
            chunk_index += 1
        if end >= len(normalized):
            break
        start = max(start + 1, end - overlap)
    return chunks


def _build_chunks(pages: list[dict[str, Any]], abstract: str = "") -> list[dict[str, Any]]:
    chunks: list[dict[str, Any]] = []
    for page in pages:
        chunks.extend(
            _split_page(
                int(page["page_number"]),
                str(page.get("text") or ""),
                blocks=page.get("blocks") if isinstance(page.get("blocks"), list) else None,
            )
        )
    if abstract.strip():
        chunks.append({
            "id": uuid.uuid4().hex[:16],
            "page_number": 0,
            "chunk_index": 0,
            "section": "Abstract",
            "source_scope": "abstract",
            "text": _clean_text(abstract),
            "char_start": 0,
            "char_end": len(abstract),
            "bbox_json": "[]",
            "coordinate_mode": "text_only",
        })
    return chunks


def _project_root(project_id: str) -> Path:
    project = storage.get_project(project_id)
    if not project:
        raise ValueError("找不到这个科研项目。")
    root = Path(project["cwd"]).expanduser().resolve()
    root.mkdir(parents=True, exist_ok=True)
    return root


def _is_forbidden_ip(address: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    if (
        address.is_loopback
        or address.is_private
        or address.is_link_local
        or address.is_reserved
        or address.is_multicast
        or address.is_unspecified
    ):
        return True
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        return _is_forbidden_ip(address.ipv4_mapped)
    if isinstance(address, ipaddress.IPv4Address) and address in ipaddress.IPv4Network("169.254.0.0/16"):
        return True
    return False


def _is_safe_redirect_url(url: str) -> bool:
    """Check if a redirect URL is safe (not SSRF)."""
    parsed = urlparse(str(url or "").strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        return False
    hostname = parsed.hostname.casefold()
    # Reject localhost variants
    if hostname in {"localhost", "localhost.localdomain"} or hostname.endswith(".local"):
        return False
    # Reject local/internal IP literals
    try:
        address = ipaddress.ip_address(hostname)
    except ValueError:
        address = None
    if address and _is_forbidden_ip(address):
        return False
    return True


def _validate_resolved_host_ips(url: str) -> None:
    """Resolve hostname via DNS and block any local/private/link-local IP targets."""
    import socket

    parsed = urlparse(str(url or "").strip())
    hostname = (parsed.hostname or "").strip()
    if not hostname:
        raise ValueError(f"已拦截缺少主机名的重定向地址：{url}")
    try:
        literal = ipaddress.ip_address(hostname)
    except ValueError:
        literal = None
    if literal is not None:
        if _is_forbidden_ip(literal):
            raise ValueError(f"已拦截重定向到本地/内网地址：{url}")
        return
    try:
        infos = socket.getaddrinfo(hostname, None)
    except OSError:
        return
    for info in infos:
        sockaddr = info[4]
        if not sockaddr:
            continue
        try:
            addr = ipaddress.ip_address(sockaddr[0])
        except ValueError:
            continue
        if _is_forbidden_ip(addr):
            raise ValueError(f"已拦截重定向到本地/内网解析地址：{url}")


def _safe_download_url(url: str) -> str:
    parsed = urlparse(str(url or "").strip())
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password:
        raise ValueError("全文下载地址必须是无凭据的 HTTP(S) 地址。")
    if not _is_safe_redirect_url(str(url)):
        raise ValueError("已拦截本地或内网全文地址，避免 SSRF。")
    privacy.check_endpoint_allowed(str(url), load_config().privacy, model_name="literature-pdf")
    return str(url)


async def _download_pdf_with_redirect_check(
    client: httpx.AsyncClient,
    url: str,
    max_redirects: int = 3,
    current_redirect: int = 0,
) -> bytes:
    """Download PDF with controlled manual redirect validation (follow_redirects=False) to prevent SSRF."""
    from urllib.parse import urljoin

    if current_redirect > max_redirects:
        raise ValueError(f"重定向次数超出上限 ({max_redirects})，已拦截以防止 SSRF。")

    async with client.stream(
        "GET",
        url,
        headers={"Accept": "application/pdf,application/octet-stream"},
        follow_redirects=False,
    ) as response:
        if response.is_redirect or response.status_code in {301, 302, 303, 307, 308}:
            if current_redirect >= max_redirects:
                raise ValueError(f"重定向次数超出上限 ({max_redirects})，已拦截以防止 SSRF。")
            redirect_loc = str(response.headers.get("location", "")).strip()
            if not redirect_loc:
                raise ValueError("重定向响应缺少 location 头。")
            redirect_url = urljoin(url, redirect_loc)
            if not _is_safe_redirect_url(redirect_url):
                raise ValueError(f"已拦截重定向到不安全的地址：{redirect_url}")
            privacy.check_endpoint_allowed(redirect_url, load_config().privacy, model_name="literature-pdf")
            _validate_resolved_host_ips(redirect_url)
            return await _download_pdf_with_redirect_check(
                client, redirect_url, max_redirects, current_redirect + 1
            )

        response.raise_for_status()
        data = bytearray()
        async for block in response.aiter_bytes(1024 * 1024):
            data.extend(block)
            if len(data) > MAX_PDF_BYTES:
                raise ValueError("PDF 超过 64 MB 大小限制。")
        return bytes(data)


async def _download_pdf(url_or_doi: str) -> bytes:
    raw_target = str(url_or_doi or "").strip()
    if not raw_target:
        raise ValueError("全文下载地址或 DOI 不能为空。")
    is_http = raw_target.lower().startswith(("http://", "https://"))
    is_bare_identifier = (not is_http) and bool(literature._doi(raw_target) or literature.extract_arxiv_id(raw_target))
    if is_bare_identifier:
        privacy.check_endpoint_allowed("https://api.openalex.org/works", load_config().privacy, model_name="literature-pdf")
        target = raw_target
    else:
        target = _safe_download_url(raw_target)

    preferred = getattr(fulltext, "download_academic_pdf", None)
    if callable(preferred):
        with tempfile.TemporaryDirectory(prefix="probelab_pdf_") as tmp_dir:
            result = preferred(target, tmp_dir)
            if inspect.isawaitable(result):
                result = await result
            raw_bytes: bytes | None = None
            if isinstance(result, bytes):
                raw_bytes = result
            elif isinstance(result, tuple) and result and isinstance(result[0], bytes):
                raw_bytes = result[0]
            elif isinstance(result, dict):
                if result.get("ok") is False:
                    raise ValueError(str(result.get("error") or "全文接口下载失败。"))
                path_val = result.get("path")
                if path_val:
                    pdf_file = Path(str(path_val))
                    if pdf_file.is_file():
                        raw_bytes = pdf_file.read_bytes()
                if raw_bytes is None:
                    cand = result.get("content") or result.get("bytes") or result.get("raw")
                    if isinstance(cand, bytes):
                        raw_bytes = cand
            if isinstance(raw_bytes, bytes):
                magic_pos = raw_bytes[:1024].find(b"%PDF-")
                if magic_pos >= 0:
                    pdf_data = raw_bytes[magic_pos:]
                    if len(pdf_data) > MAX_PDF_BYTES:
                        raise ValueError("PDF 超过 64 MB 大小限制。")
                    return pdf_data
            raise ValueError("全文接口返回的内容不是合法 PDF。")

    if is_bare_identifier:
        raise ValueError("当前全文下载组件不可用，无法解析 DOI/arXiv。")
    # P0: SSRF防护 - 关闭 httpx 自动跟随，手动受控重定向 (max_redirects=3) 且每次跳转均校验目标 Host/解析 IP
    async with httpx.AsyncClient(timeout=25.0, follow_redirects=False) as client:
        raw = await _download_pdf_with_redirect_check(client, target, max_redirects=3)
    if not raw.startswith(b"%PDF-"):
        raise ValueError("下载内容不是合法 PDF，已拒绝写入文献库。")
    return raw


def list_all_library_papers(
    project_id: str,
    query: str = "",
    *,
    batch_size: int = 1000,
) -> list[dict[str, Any]]:
    """Traverse all papers in a project without any 500-row truncation."""
    step = max(1, min(storage.MAX_PROJECT_PAPERS_LIMIT, int(batch_size)))
    all_papers: list[dict[str, Any]] = []
    offset = 0
    while True:
        batch = storage.list_project_papers(project_id, query=query, limit=step, offset=offset)
        if not batch:
            break
        all_papers.extend(batch)
        if len(batch) < step:
            break
        offset += len(batch)
    return all_papers


def _compute_library_stats(
    project_id: str,
    query: str,
    page_papers: list[dict[str, Any]],
    total_count: int,
    offset: int,
) -> dict[str, int]:
    if offset == 0 and len(page_papers) == total_count:
        with_abstract = sum(1 for paper in page_papers if str(paper.get("abstract") or "").strip())
        with_fulltext = sum(
            1
            for paper in page_papers
            if str(paper.get("fulltext_status") or "") == "indexed"
            or int(paper.get("fulltext_pages") or 0) > 0
            or int(paper.get("page_count") or 0) > 0
        )
        chunk_count = sum(int(paper.get("chunk_count") or 0) for paper in page_papers)
        fulltext_pages = sum(int(paper.get("fulltext_pages") or 0) for paper in page_papers)
        return {
            "total": total_count,
            "with_abstract": with_abstract,
            "with_fulltext": with_fulltext,
            "fulltext_pages": fulltext_pages,
            "chunk_count": chunk_count,
        }

    q_clean = str(query or "").strip()
    where_sql = "project_id = ?"
    where_p_sql = "p.project_id = ?"
    params: list[Any] = [project_id]
    if q_clean:
        needle = f"%{q_clean}%"
        where_sql += " AND (title LIKE ? OR doi LIKE ? OR abstract LIKE ? OR journal LIKE ?)"
        where_p_sql += " AND (p.title LIKE ? OR p.doi LIKE ? OR p.abstract LIKE ? OR p.journal LIKE ?)"
        params.extend([needle, needle, needle, needle])

    with storage.get_conn() as conn:
        agg = conn.execute(
            f"""
            SELECT
                COALESCE(SUM(CASE WHEN TRIM(COALESCE(abstract, '')) != '' THEN 1 ELSE 0 END), 0) AS with_abstract,
                COALESCE(SUM(chunk_count), 0) AS chunk_count,
                COALESCE(SUM(CASE
                    WHEN fulltext_status = 'indexed' OR page_count > 0 OR EXISTS (
                        SELECT 1 FROM paper_chunks c
                        WHERE c.project_id = project_papers.project_id
                          AND c.paper_id = project_papers.id
                          AND c.source_scope = 'fulltext'
                          AND c.page_number > 0
                    ) THEN 1 ELSE 0 END), 0) AS with_fulltext
            FROM project_papers
            WHERE {where_sql}
            """,
            params,
        ).fetchone()
        ft_row = conn.execute(
            f"""
            SELECT COALESCE(SUM(paper_pages), 0) AS fulltext_pages
            FROM (
                SELECT c.paper_id, COUNT(DISTINCT c.page_number) AS paper_pages
                FROM paper_chunks c
                INNER JOIN project_papers p
                    ON p.id = c.paper_id AND p.project_id = c.project_id
                WHERE c.source_scope = 'fulltext'
                  AND c.page_number > 0
                  AND {where_p_sql}
                GROUP BY c.paper_id
            )
            """,
            params,
        ).fetchone()
        return {
            "total": total_count,
            "with_abstract": int(agg["with_abstract"] or 0) if agg else 0,
            "with_fulltext": int(agg["with_fulltext"] or 0) if agg else 0,
            "fulltext_pages": int(ft_row["fulltext_pages"] or 0) if ft_row else 0,
            "chunk_count": int(agg["chunk_count"] or 0) if agg else 0,
        }


def list_library_papers(
    project_id: str,
    query: str = "",
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    """List project papers with offset/limit pagination and full library total_count."""
    safe_limit = max(1, min(storage.MAX_PROJECT_PAPERS_LIMIT, int(limit)))
    safe_offset = max(0, int(offset))
    papers = storage.list_project_papers(project_id, query=query, limit=safe_limit, offset=safe_offset)
    total_count = storage.count_project_papers(project_id, query=query)
    stats = _compute_library_stats(project_id, query, papers, total_count, safe_offset)
    return {
        "papers": papers,
        "total": total_count,
        "total_count": total_count,
        "limit": safe_limit,
        "offset": safe_offset,
        "has_more": (safe_offset + len(papers)) < total_count,
        "stats": stats,
    }


async def ingest_local_pdf(project_id: str, raw: bytes, filename: str = "paper.pdf", metadata: dict[str, Any] | None = None) -> dict[str, Any]:
    if not raw.startswith(b"%PDF-"):
        raise ValueError("上传文件不是合法 PDF（缺少 %PDF- 文件头）。")
    if len(raw) > MAX_PDF_BYTES:
        raise ValueError("PDF 超过 64 MB 大小限制。")
    pdf_citations_jobs.ensure_r8_schema()
    try:
        pages, pdf_metadata = await asyncio.wait_for(
            asyncio.to_thread(_extract_pdf_pages, raw),
            timeout=PDF_PARSE_TIMEOUT_SEC,
        )
    except asyncio.TimeoutError as exc:
        raise ValueError("PDF 解析超时，请检查文件是否损坏或页流异常。") from exc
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
    await asyncio.to_thread(target.write_bytes, raw)
    storage.update_project_paper(
        project_id,
        paper["id"],
        local_pdf_path=str(target),
        page_count=len(pages),
        fulltext_status="indexed",
    )
    chunks = await asyncio.to_thread(_build_chunks, pages, paper_metadata.get("abstract", ""))
    stored_chunks = await asyncio.to_thread(storage.replace_paper_chunks, project_id, paper["id"], chunks)
    await asyncio.to_thread(
        pdf_citations_jobs.save_paper_layout_and_chunk_bboxes,
        project_id,
        paper["id"],
        pages,
        stored_chunks,
        chunks,
    )
    stored_chunks = storage.list_paper_chunks(project_id, paper["id"])
    final_paper = storage.get_project_paper(project_id, paper["id"])
    has_blocks = any(pg.get("coordinate_mode") == "pdf_blocks" for pg in pages)
    return {
        "ok": True,
        "paper": final_paper,
        "chunks": stored_chunks,
        "page_count": len(pages),
        "chunk_count": len(stored_chunks),
        "coordinate_mode": "pdf_blocks" if has_blocks else "text_only",
    }


async def fetch_fulltext(project_id: str, paper_id: str) -> dict[str, Any]:
    paper = storage.get_project_paper(project_id, paper_id)
    if not paper:
        raise ValueError("找不到该项目文献。")
    local_path = Path(str(paper.get("local_pdf_path") or ""))
    if local_path.is_file():
        local_bytes = await asyncio.to_thread(local_path.read_bytes)
        return await ingest_local_pdf(project_id, local_bytes, local_path.name, paper)
    candidates: list[str] = []
    for raw_cand in (paper.get("oa_pdf_url"), paper.get("arxiv_id"), paper.get("doi")):
        cand = str(raw_cand or "").strip()
        if cand and cand not in candidates:
            candidates.append(cand)
    if not candidates:
        storage.update_project_paper(project_id, paper_id, fulltext_status="failed")
        raise ValueError("该文献没有可用的开放获取 PDF 地址或 DOI/arXiv 标识。")
    last_exc: Exception | None = None
    for candidate in candidates:
        try:
            raw = await _download_pdf(candidate)
            return await ingest_local_pdf(
                project_id,
                raw,
                f"{paper_id}.pdf",
                {**paper, "source_type": paper.get("source_type") or "search"},
            )
        except Exception as exc:
            last_exc = exc
            if type(exc).__name__ == "PrivacyBlockedError":
                storage.update_project_paper(project_id, paper_id, fulltext_status="failed")
                raise
    storage.update_project_paper(project_id, paper_id, fulltext_status="failed")
    assert last_exc is not None
    raise last_exc


async def collect_to_library(project_id: str, executor: Any, request: dict[str, Any]) -> dict[str, Any]:
    query = _clean_text(request.get("query"))
    if not query:
        raise ValueError("请输入文献检索需求。")
    config = load_config()
    if config.privacy.mode == "local_only":
        warning_text = "纯本地隐私模式已拦截外部文献检索；可上传本地 PDF 到项目文献库。"
        total_count = storage.count_project_papers(project_id)
        return {
            "ok": False,
            "query": query,
            "papers": [],
            "stored": [],
            "fetched": [],
            "added": 0,
            "updated": 0,
            "pdfs_indexed": 0,
            "library_count": total_count,
            "total_count": total_count,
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
    existing_ids = {paper["id"] for paper in list_all_library_papers(project_id)}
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
    total_count = storage.count_project_papers(project_id)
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
        "library_count": total_count,
        "total_count": total_count,
    }


_ZOTERO_ITEM_TYPE_MAP: dict[str, str] = {
    "journalArticle": "article",
    "magazineArticle": "article",
    "newspaperArticle": "article",
    "conferencePaper": "inproceedings",
    "book": "book",
    "bookSection": "incollection",
    "thesis": "phdthesis",
    "report": "techreport",
    "preprint": "misc",
    "manuscript": "unpublished",
}


async def import_from_zotero(project_id: str) -> dict[str, Any]:
    pdf_citations_jobs.ensure_r8_schema()
    endpoint = "http://127.0.0.1:23119/api/users/0/items"
    page_size = 100
    max_pages = 100
    start = 0
    pages_fetched = 0
    raw_items_all: list[Any] = []
    seen_item_keys: set[str] = set()
    warnings: list[str] = []

    try:
        # P0: SSRF防护 - Zotero 本地端口导入保留明确的本机回环白名单，禁止跨主机自动重定向
        async with httpx.AsyncClient(timeout=4.0, follow_redirects=False) as client:
            for _page_idx in range(max_pages):
                response = await client.get(endpoint, params={"format": "json", "limit": page_size, "start": start})
                if response.status_code >= 400:
                    response.raise_for_status()
                payload = response.json()
                pages_fetched += 1
                batch = payload.get("data", payload) if isinstance(payload, dict) else payload
                if not isinstance(batch, list) or not batch:
                    break

                batch_keys: list[str] = []
                for idx_in_batch, it in enumerate(batch):
                    if isinstance(it, dict):
                        d = it.get("data", it) if isinstance(it.get("data"), dict) else it
                        k = str(it.get("key") or d.get("key") or f"idx_{start}_{idx_in_batch}")
                    else:
                        k = f"idx_{start}_{idx_in_batch}"
                    batch_keys.append(k)

                if start > 0 and batch_keys and all(k in seen_item_keys for k in batch_keys):
                    warnings.append("Zotero 本地接口在分页偏移后返回了重复条目，已停止继续翻页。")
                    break

                seen_item_keys.update(batch_keys)
                raw_items_all.extend(batch)

                total_hdr = response.headers.get("Total-Results") or response.headers.get("total-results")
                total_results: int | None = None
                if total_hdr and str(total_hdr).strip().isdigit():
                    total_results = int(str(total_hdr).strip())

                start += len(batch)
                if len(batch) < page_size:
                    break
                if total_results is not None and start >= total_results:
                    break
            else:
                warnings.append(f"Zotero 分页已达到单次同步上限（{max_pages * page_size} 条），其余条目未继续拉取。")
    except Exception:
        if pages_fetched == 0:
            message = "未检测到本机 Zotero；可直接使用软件自带项目文献库。"
            return {
                "ok": False,
                "zotero_reachable": False,
                "imported": 0,
                "papers": [],
                "pages_fetched": 0,
                "skipped_attachments": 0,
                "skipped_notes": 0,
                "skipped_count": 0,
                "warnings": [],
                "message": message,
                "error": message,
            }
        warnings.append("Zotero 分页拉取中途断开，已保留已成功读取的题录。")

    imported: list[dict[str, Any]] = []
    skipped_attachments = 0
    skipped_notes = 0
    skipped_other = 0
    for item in raw_items_all:
        data = item.get("data", item) if isinstance(item, dict) else None
        if not isinstance(data, dict):
            skipped_other += 1
            continue
        item_type = str(data.get("itemType") or "")
        if item_type == "attachment":
            skipped_attachments += 1
            continue
        if item_type == "note":
            skipped_notes += 1
            continue
        if not str(data.get("title") or "").strip() and not str(data.get("DOI") or "").strip():
            skipped_other += 1
            continue

        authors = [
            _clean_text(" ".join(filter(None, (creator.get("firstName"), creator.get("lastName"), creator.get("name")))))
            for creator in data.get("creators") or [] if isinstance(creator, dict)
        ]
        tags = [
            _clean_text(t.get("tag") if isinstance(t, dict) else t)
            for t in data.get("tags") or []
            if _clean_text(t.get("tag") if isinstance(t, dict) else t)
        ]
        mapped_entry_type = _ZOTERO_ITEM_TYPE_MAP.get(item_type, "article")
        saved, _action = pdf_citations_jobs.atomic_upsert_project_paper(
            project_id,
            {
                "title": data.get("title"),
                "authors": authors,
                "year": _year_from_text(str(data.get("date") or "")),
                "journal": data.get("publicationTitle") or data.get("proceedingsTitle") or data.get("bookTitle") or "",
                "doi": citation_io.normalize_doi(data.get("DOI") or "") or str(data.get("DOI") or ""),
                "abstract": data.get("abstractNote") or "",
                "bibtex_key": data.get("key") or "",
                "entry_type": mapped_entry_type,
                "volume": str(data.get("volume") or ""),
                "issue": str(data.get("issue") or ""),
                "pages": str(data.get("pages") or ""),
                "tags": tags,
                "source_type": "zotero",
                "fulltext_status": "abstract_only" if data.get("abstractNote") else "none",
            },
            skip_if_duplicate=False,
        )
        imported.append(saved)

    skipped_count = skipped_attachments + skipped_notes + skipped_other
    if skipped_attachments or skipped_notes:
        warnings.append(
            f"已跳过 {skipped_attachments} 条附件与 {skipped_notes} 条独立笔记条目（仅导入主文献题录）。"
        )
    if skipped_other:
        warnings.append(f"已跳过 {skipped_other} 条缺少题名和 DOI 的无效条目。")

    message = "已只读导入 Zotero 题录，未写入 Zotero 数据库。"
    return {
        "ok": True,
        "zotero_reachable": True,
        "imported": len(imported),
        "papers": imported,
        "pages_fetched": pages_fetched,
        "skipped_attachments": skipped_attachments,
        "skipped_notes": skipped_notes,
        "skipped_count": skipped_count,
        "warnings": warnings,
        "message": message,
        "error": "",
    }


def _normalise_quote(value: Any) -> str:
    text = _clean_text(value).casefold()
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", text)


def _decode_chunk_blocks(chunk: dict[str, Any]) -> list[dict[str, Any]]:
    raw = chunk.get("bbox_json")
    if isinstance(raw, list):
        return [b for b in raw if isinstance(b, dict)]
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return [b for b in parsed if isinstance(b, dict)]
        except ValueError:
            pass
    return []


def verify_cell_provenance(project_id: str, paper_id: str, cell: dict[str, Any] | None) -> dict[str, Any]:
    pdf_citations_jobs.ensure_r8_schema()
    result = dict(cell or {})
    quote = _clean_text(result.get("exact_quote"))
    result.setdefault("value", "")
    result["exact_quote"] = quote
    result["quote_verified"] = False
    result["fuzzy_match"] = False
    result["match_kind"] = "none"
    result["match_score"] = 0.0
    result["source_scope"] = "unverified"
    result["page_number"] = None
    result["verification_note"] = ""
    if not quote:
        return result
    quote_key = _normalise_quote(quote)
    if not quote_key:
        return result

    quote_tokens = set(re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]", quote.casefold()))
    best_exact: dict[str, Any] | None = None
    best_fuzzy: tuple[float, dict[str, Any]] | None = None

    for chunk in storage.list_paper_chunks(project_id, paper_id):
        chunk_text = str(chunk.get("text") or "")
        text_key = _normalise_quote(chunk_text)
        if quote_key in text_key:
            if best_exact is None or (
                best_exact.get("source_scope") != "fulltext" and chunk.get("source_scope") == "fulltext"
            ):
                best_exact = chunk
                if chunk.get("source_scope") == "fulltext":
                    break
        else:
            text_tokens = set(re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]", chunk_text.casefold()))
            score = len(quote_tokens & text_tokens) / max(1, len(quote_tokens))
            if score >= 0.72 and (
                best_fuzzy is None
                or score > best_fuzzy[0]
                or (score == best_fuzzy[0] and chunk.get("source_scope") == "fulltext")
            ):
                best_fuzzy = (score, chunk)

    if best_exact is not None:
        blocks = _decode_chunk_blocks(best_exact)
        result.update({
            "page_number": int(best_exact.get("page_number") or 0),
            "match_score": 1.0,
            "quote_verified": True,
            "fuzzy_match": False,
            "match_kind": "exact_substring",
            "source_scope": str(best_exact.get("source_scope") or "unverified"),
            "verification_note": "",
            "coordinate_mode": "pdf_blocks" if blocks else "text_only",
            "matched_blocks": blocks,
        })
    elif best_fuzzy is not None:
        score, chunk = best_fuzzy
        blocks = _decode_chunk_blocks(chunk)
        cand_page = int(chunk.get("page_number") or 0)
        result.update({
            "page_number": cand_page,
            "match_score": round(float(score), 4),
            "quote_verified": False,
            "fuzzy_match": True,
            "match_kind": "token_overlap",
            "source_scope": "unverified",
            "candidate_source_scope": str(chunk.get("source_scope") or "unverified"),
            "verification_note": (
                f"仅检测到词袋模糊重合（相似度 {score:.0%}，候选第 {cand_page} 页），"
                "非原文逐字精确子串，严禁视为已核验，请人工对照原文复核。"
            ),
            "coordinate_mode": "pdf_blocks" if blocks else "text_only",
            "matched_blocks": blocks,
        })
    else:
        result["verification_note"] = "原文分块中未找到匹配摘录。"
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


def _build_query_citations(
    project_id: str,
    chunks: list[dict[str, Any]],
    paper_cache: dict[str, dict[str, Any] | None] | None = None,
) -> list[dict[str, Any]]:
    cache = paper_cache if paper_cache is not None else {}
    citations: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, int | None]] = set()
    for chunk in chunks:
        paper_id = str(chunk.get("paper_id") or "")
        if paper_id not in cache:
            cache[paper_id] = storage.get_project_paper(project_id, paper_id) if paper_id else None
        paper = cache.get(paper_id) or {}
        raw_page = int(chunk.get("page_number") or 0)
        scope = str(chunk.get("source_scope") or "fulltext")
        page_num: int | None = raw_page if (raw_page > 0 and scope != "abstract") else None
        dedup_key = (paper_id, page_num)
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)
        label = format_human_citation(paper, page_num, scope)
        year_raw = paper.get("year")
        try:
            year_val: int | None = int(year_raw) if year_raw is not None and str(year_raw).strip() else None
        except (TypeError, ValueError):
            year_val = None
        exact_quote = _clean_text(chunk.get("evidence") or str(chunk.get("text") or "")[:280])
        citations.append({
            "index": len(citations) + 1,
            "label": label,
            "paper_id": paper_id,
            "title": str(paper.get("title") or "未命名文献"),
            "year": year_val,
            "page_number": page_num,
            "exact_quote": exact_quote,
        })
    return citations


async def query_library(project_id: str, query: str, limit: int = 20, paper_ids: list[str] | None = None, use_rcs: bool = True, llm_fn: Callable[[str], Any] | None = None) -> dict[str, Any]:
    chunks = storage.search_paper_chunks(project_id, query, limit=limit, paper_ids=paper_ids)
    paper_cache: dict[str, dict[str, Any] | None] = {}
    for chunk in chunks:
        pid = str(chunk.get("paper_id") or "")
        if pid and pid not in paper_cache:
            paper_cache[pid] = storage.get_project_paper(project_id, pid)
        chunk["citation"] = format_human_citation(
            paper_cache.get(pid),
            chunk.get("page_number"),
            str(chunk.get("source_scope") or "fulltext"),
        )
    papers_by_id = {pid: p for pid, p in paper_cache.items() if p}
    if not chunks:
        return {
            "ok": True,
            "query": query,
            "mode": "bm25_only",
            "chunks": [],
            "hits": [],
            "citations": [],
            "answer": "",
            "synthesis": "",
            "warning": "未在项目文献库中找到匹配原文分块。",
            "requires_model": False,
        }
    active_llm = llm_fn
    if use_rcs and active_llm is None:
        active_llm = (lambda prompt: _configured_llm(project_id, prompt))
    if not use_rcs or active_llm is None:
        citations = _build_query_citations(project_id, chunks, paper_cache)
        return {
            "ok": True,
            "query": query,
            "mode": "bm25_only",
            "chunks": chunks,
            "hits": _build_query_hits(project_id, chunks),
            "citations": citations,
            "answer": "",
            "synthesis": "",
            "warning": "当前为 BM25 原文检索；未调用语义模型，不对文献做未经验证的综合推断，请直接查阅下方原文证据卡片。",
            "requires_model": False,
        }
    prompt = "\n".join([
        "请对以下项目文献原文分块做 RCS 相关性重排与证据综合。只能使用给出的原文和人类可读引文标签（如 [首作姓氏等, 年份, p.N]），严禁在正文输出任何十六进制 ID。",
        f"研究问题：{query}",
        "请返回 JSON：{\"answer\": \"带 [首作姓氏等, 年份, p.N] 角标的精炼证据综合\", \"scores\": [{\"chunk_id\": \"...\", \"score\": 0-10, \"evidence\": \"原文短摘\"}]}",
        *[
            f"chunk_id={chunk['id']} citation={chunk['citation']} title={str((papers_by_id.get(chunk['paper_id']) or {}).get('title') or '')[:80]} page={chunk['page_number']} text={chunk['text']}"
            for chunk in chunks
        ],
    ])
    raw_response = await _invoke_llm(active_llm, prompt)
    if not raw_response:
        citations = _build_query_citations(project_id, chunks, paper_cache)
        return {
            "ok": True,
            "query": query,
            "mode": "bm25_only",
            "chunks": chunks,
            "hits": _build_query_hits(project_id, chunks),
            "citations": citations,
            "answer": "",
            "synthesis": "",
            "warning": "语义模型不可用，已降级为 BM25 原文检索，请直接查阅下方原文证据卡片。",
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
    # Include all project papers in sanitization map in case the model mentions another known paper ID
    all_proj_papers = {p["id"]: p for p in list_all_library_papers(project_id)}
    all_proj_papers.update(papers_by_id)
    if answer:
        answer = _sanitize_answer_paper_ids(answer, all_proj_papers, chunks)
    if not answer:
        answer = "\n".join(f"{chunk['citation']} {chunk.get('evidence') or chunk['text']}" for chunk in chunks[:5])
    if not re.search(r"\[[^\]]+,\s*(?:p\.\d+|abstract)\]", answer):
        answer += "\n" + "\n".join(f"{chunk['citation']} {chunk.get('evidence') or chunk['text']}" for chunk in chunks[:3])
    answer = _sanitize_answer_paper_ids(answer, all_proj_papers, chunks)
    citations = _build_query_citations(project_id, chunks, paper_cache)
    return {
        "ok": True,
        "query": query,
        "mode": "rcs",
        "chunks": chunks,
        "hits": _build_query_hits(project_id, chunks),
        "citations": citations,
        "answer": answer,
        "synthesis": answer,
        "warning": "",
        "requires_model": False,
    }


def _select_paper_chunks_for_matrix(
    project_id: str,
    paper_id: str,
    columns: list[str],
    *,
    max_chunks: int = MATRIX_MAX_CHUNKS_PER_PAPER,
    max_chars: int = MATRIX_MAX_CHARS_PER_PAPER,
) -> list[dict[str, Any]]:
    """Recall Top-K column-relevant chunks for a single paper within a bounded context budget."""
    all_chunks = storage.list_paper_chunks(project_id, paper_id)
    if not all_chunks:
        return []
    ordered_selected: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    def _add(chunk: dict[str, Any]) -> None:
        cid = str(chunk.get("id") or "")
        if cid and cid not in seen_ids:
            seen_ids.add(cid)
            ordered_selected.append(chunk)

    # 1. BM25 recall using combined column names + per-column targeted recall
    if len(all_chunks) > max_chunks:
        combined_hits = storage.search_paper_chunks(
            project_id, " ".join(columns), limit=max_chunks, paper_ids=[paper_id]
        )
        for hit in combined_hits:
            _add(hit)
        for col in columns:
            for hit in storage.search_paper_chunks(project_id, col, limit=2, paper_ids=[paper_id]):
                _add(hit)
        # Ensure abstract chunk is available for provenance fallback
        for chunk in all_chunks:
            if chunk.get("source_scope") == "abstract":
                _add(chunk)
        # Fill remaining slots in document order
        for chunk in all_chunks:
            if len(ordered_selected) >= max_chunks:
                break
            _add(chunk)
    else:
        for chunk in all_chunks:
            _add(chunk)

    bounded: list[dict[str, Any]] = []
    used_chars = 0
    for chunk in ordered_selected[:max_chunks]:
        text = str(chunk.get("text") or "")
        remaining = max_chars - used_chars
        if remaining <= 80:
            break
        trimmed = text[:remaining]
        bounded.append({
            "page_number": int(chunk.get("page_number") or 0),
            "section": str(chunk.get("section") or ""),
            "source_scope": str(chunk.get("source_scope") or "fulltext"),
            "text": trimmed,
        })
        used_chars += len(trimmed)
    return bounded


def _extract_cells_from_map_response(parsed: Any, paper_id: str, columns: list[str]) -> dict[str, Any]:
    """Parse either per-paper Map output or legacy batch-rows output into a {column: cell} dict."""
    if isinstance(parsed, dict):
        if isinstance(parsed.get("cells"), dict):
            return parsed["cells"]
        rows = parsed.get("rows")
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, dict) and str(row.get("paper_id") or row.get("id") or "") == paper_id:
                    return row.get("cells") if isinstance(row.get("cells"), dict) else row
            if rows and isinstance(rows[0], dict):
                return rows[0].get("cells") if isinstance(rows[0].get("cells"), dict) else rows[0]
        if any(col in parsed for col in columns):
            return parsed
    elif isinstance(parsed, list):
        for row in parsed:
            if isinstance(row, dict) and str(row.get("paper_id") or row.get("id") or "") == paper_id:
                return row.get("cells") if isinstance(row.get("cells"), dict) else row
        if parsed and isinstance(parsed[0], dict):
            return parsed[0].get("cells") if isinstance(parsed[0].get("cells"), dict) else parsed[0]
    return {}


async def generate_matrix(
    project_id: str,
    paper_ids: list[str] | None = None,
    title: str = "文献对比矩阵",
    columns: list[str] | None = None,
    llm_fn: Callable[[str], Any] | None = None,
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    selected = [storage.get_project_paper(project_id, paper_id) for paper_id in paper_ids or []]
    papers = [paper for paper in selected if paper]
    if not papers:
        papers = storage.list_project_papers(project_id, limit=limit, offset=offset)
    total_count = storage.count_project_papers(project_id)
    papers_by_id = {paper["id"]: paper for paper in papers}
    matrix_columns = [str(column).strip() for column in (columns or DEFAULT_MATRIX_COLUMNS) if str(column).strip()][:12] or list(DEFAULT_MATRIX_COLUMNS)
    active_llm = llm_fn
    if active_llm is None:
        active_llm = lambda prompt: _configured_llm(project_id, prompt)

    if not papers:
        matrix = storage.save_literature_matrix(project_id, title, matrix_columns, [], {"total": 0, "verified": 0, "unverified": 0, "fulltext": 0, "abstract": 0}, "rcs_verified")
        matrix = enrich_matrix(project_id, matrix, papers_by_id)
        return {
            "ok": True,
            "matrix": matrix,
            "papers": [],
            "total_count": total_count,
            "extraction_mode": "rcs_verified",
            "requires_model": False,
            "verification_summary": {"total": 0, "verified": 0, "unverified": 0, "fulltext": 0, "abstract": 0},
        }

    # Map stage: concurrently extract structured column cells per paper using bounded Top-K chunks
    sem = asyncio.Semaphore(MATRIX_MAP_CONCURRENCY)

    async def _map_one_paper(paper: dict[str, Any]) -> tuple[dict[str, Any], str]:
        selected_chunks = _select_paper_chunks_for_matrix(project_id, paper["id"], matrix_columns)
        paper_prompt = "\n".join([
            "请基于下面单篇论文的召回原文分块抽取结构化对比列值。严禁凭标题补写；每个单元格必须包含 value、page_number、exact_quote。",
            "请只返回 JSON：{\"paper_id\": \"...\", \"cells\": {\"列名\": {\"value\": \"...\", \"page_number\": 2, \"exact_quote\": \"原文逐字摘录\"}}}。",
            f"目标列：{json.dumps(matrix_columns, ensure_ascii=False)}",
            f"paper_id={paper['id']} title={paper['title']} year={paper.get('year') or ''} abstract={str(paper.get('abstract') or '')[:1200]}",
            "chunks=" + json.dumps(selected_chunks, ensure_ascii=False),
        ])
        async with sem:
            raw_resp = await _invoke_llm(active_llm, paper_prompt)
        return paper, raw_resp

    map_results = await asyncio.gather(*(_map_one_paper(paper) for paper in papers))
    if all(not raw_resp for _, raw_resp in map_results):
        matrix = storage.save_literature_matrix(project_id, title, matrix_columns, [], {"total": 0, "verified": 0, "unverified": 0}, "requires_model")
        matrix = enrich_matrix(project_id, {**matrix, "requires_model": True, "model_error": MODEL_REQUIRED_MSG}, papers_by_id)
        return {
            "ok": False,
            "matrix": matrix,
            "papers": papers,
            "total_count": total_count,
            "extraction_mode": "requires_model",
            "requires_model": True,
            "model_error": MODEL_REQUIRED_MSG,
        }

    # Reduce stage: verify every single cell's provenance against stored chunks and assemble matrix
    verified_rows: list[dict[str, Any]] = []
    total = verified = fulltext_count = abstract_count = 0
    for paper, raw_response in map_results:
        paper_id = paper["id"]
        parsed = _parse_json_response(raw_response, {}) if raw_response else {}
        source_cells = _extract_cells_from_map_response(parsed, paper_id, matrix_columns)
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
        verified_rows.append({
            "paper_id": paper_id,
            "title": str(paper.get("title") or "未命名文献"),
            "year": paper.get("year"),
            "doi": str(paper.get("doi") or ""),
            "fulltext_status": str(paper.get("fulltext_status") or "none"),
            "cells": cells,
        })
    summary = {"total": total, "verified": verified, "unverified": total - verified, "fulltext": fulltext_count, "abstract": abstract_count}
    matrix = storage.save_literature_matrix(project_id, title, matrix_columns, verified_rows, summary, "rcs_verified")
    matrix = enrich_matrix(project_id, matrix, papers_by_id)
    return {
        "ok": True,
        "matrix": matrix,
        "papers": papers,
        "total_count": total_count,
        "extraction_mode": "rcs_verified",
        "requires_model": False,
        "verification_summary": summary,
    }


def export_bibtex(project_id: str) -> str:
    papers = pdf_citations_jobs.list_all_project_papers(project_id)
    return citation_io.export_papers_to_bibtex(papers)


def get_pdf_path(project_id: str, paper_id: str) -> Path | None:
    paper = storage.get_project_paper(project_id, paper_id)
    if not paper or not paper.get("local_pdf_path"):
        return None
    root = _project_root(project_id)
    candidate = Path(str(paper["local_pdf_path"])).expanduser().resolve()
    if root != candidate and root not in candidate.parents:
        return None
    return candidate if candidate.is_file() else None
