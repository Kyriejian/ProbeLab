"""Page-preserving PDF ingestion and safe general open-access fulltext fetching."""
from __future__ import annotations

import asyncio
import hashlib
import io
import ipaddress
import os
import re
import socket
import unicodedata
from pathlib import Path
from typing import Any
from urllib.parse import quote, quote_plus, urlparse

import httpx
from defusedxml import ElementTree as ET
from pypdf import PdfReader

from ..files.workspace_fs import resolve_safe_path
from .literature import USER_AGENT, _doi, check_outbound_allowed, extract_arxiv_id

PAPER = "https://journal.r-project.org/articles/RJ-2022-020/RJ-2022-020.pdf"
DATA = "https://raw.githubusercontent.com/allisonhorst/palmerpenguins/8957207b78d6ccd1b4654a9dd9c9041b657478ab/inst/extdata/penguins.csv"
PDF_HASH = "ee079287d02c2222e73c71badd311beaa3f73bb0caaab3780aa8beb54e3d693c"
CSV_HASH = "f204db2c753b0937caac3cb35258562c14f073e4bbc76be24b4c51ce22767a93"
MAX_PDF = 32 * 1024 * 1024
MAX_PAGES = 250


def checksum(raw):
    return hashlib.sha256(raw).hexdigest()


def load_input(executor, path, maximum=MAX_PDF):
    file = resolve_safe_path(executor.workspace_root, path)
    if not file.is_file() or file.stat().st_size > maximum:
        raise ValueError("找不到文件或文件过大。PDF 最大 32 MiB，表格最大 16 MiB。")
    with file.open("rb") as f:
        raw = f.read(maximum + 1)
    if not raw or len(raw) > maximum:
        raise ValueError("文件为空或超过大小限制。")
    return raw


def normalize(value):
    text = unicodedata.normalize("NFKC", value).replace("\x00", "").replace("\u00ad", "")
    return " ".join(re.sub(r"(?<=[A-Za-z])-\s*\n\s*(?=[a-z])", "", text).split())


def extract(raw, allow_scans=False):
    if b"%PDF-" not in raw[:1024] or len(raw) > MAX_PDF:
        raise ValueError("没有取得有效的 PDF，请上传可阅读的全文文件。")
    try:
        reader = PdfReader(io.BytesIO(raw))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ValueError("PDF 已加密，请使用你有权阅读的解锁版本。")
        if not 1 <= len(reader.pages) <= MAX_PAGES:
            raise ValueError(f"当前支持 1 到 {MAX_PAGES} 页全文，请按章节拆分。")
        structured_pages = None
        try:
            from . import pdf_struct

            parsed = pdf_struct.parse_pdf_structured(raw)
            cand_pages = parsed.get("pages") if isinstance(parsed, dict) else None
            if isinstance(cand_pages, list) and len(cand_pages) == len(reader.pages):
                structured_pages = cand_pages
        except Exception:
            structured_pages = None

        pages = []
        length = 0
        for idx, page in enumerate(reader.pages, 1):
            text = ""
            extra: dict[str, Any] = {}
            if structured_pages is not None:
                sp = structured_pages[idx - 1]
                text = normalize(str(sp.get("text") or ""))
                if sp.get("is_two_column") is not None:
                    extra["is_two_column"] = bool(sp.get("is_two_column"))
                if sp.get("section"):
                    extra["section"] = str(sp.get("section"))
            if not text:
                text = normalize(page.extract_text() or "")
            length += len(text)
            if length > 2_500_000:
                raise ValueError("全文超过 250 万字符，请拆分。")
            pages.append({"page": idx, "text": text, "chars": len(text), **extra})
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError("PDF 解析失败，请检查文件完整性。") from exc
    if length < 60 and not allow_scans:
        raise ValueError("PDF 缺少可提取的正文，扫描件请先进行 OCR。")
    return pages


async def read_pages(raw, mode="auto", on_event=None, region=None):
    from . import lab_workers

    if mode == "off":
        return await asyncio.to_thread(extract, raw)
    pages = await asyncio.to_thread(extract, raw, True)
    if region and region["page"] > len(pages):
        raise ValueError("指定识别区域的页码超过 PDF 总页数。")
    todo = [r["page"] for r in pages if mode == "all" or r["chars"] < 60 or (region and r["page"] == region["page"])]
    if todo and (lab_workers.installed("ocr") or mode == "all" or region):
        if len(todo) > 80:
            raise ValueError("每次最多识别 80 个扫描页，请拆分后导入。")
        results = await lab_workers.execute("ocr", dict(pages=todo, **region) if region else todo, raw, 90 + 45 * len(todo), on_event)
        if [x["page"] for x in results] != todo:
            raise ValueError("OCR 返回页码不完整。")
        from . import scan_export

        await scan_export.recognize(results, region)
        for row in results:
            item = pages[row["page"] - 1]
            text = normalize(" ".join(b["text"] for b in row["blocks"]))
            item["ocr"] = row
            if text and (mode == "all" or len(text) > item["chars"]):
                item.update(source="ocr", text=text, chars=len(text), native_text=item["text"])
    if sum(r["chars"] for r in pages) > 2500000:
        raise ValueError("识别全文超过 250 万字符，请拆分。")
    if not any(r["text"] for r in pages):
        raise ValueError("未取得文字，请检查扫描清晰度和 OCR 组件。")
    return pages


async def remote_url(identifier):
    key = identifier.strip()
    match = re.fullmatch(r"(?:https://arxiv\.org/(?:abs|pdf)/|arxiv:)?(\d{4}\.\d{4,5}(?:v\d+)?)(?:\.pdf)?", key, re.I)
    if match:
        return f"https://arxiv.org/pdf/{match[1]}"
    doi = _doi(key)
    rj = re.fullmatch(r"10\.32614/(rj-\d{4}-\d{3})", doi, re.I) or re.fullmatch(
        r"https://journal\.r-project\.org/articles/(RJ-\d{4}-\d{3})/(?:\1\.pdf)?", key, re.I
    )
    if rj:
        ref = rj[1].upper()
        return f"https://journal.r-project.org/articles/{ref}/{ref}.pdf"
    if not doi or not re.fullmatch(r"10\.\d{4,9}/[A-Za-z0-9._()/;:+-]+", doi):
        raise ValueError("请输入 DOI、arXiv 编号或对应链接，也可直接上传 PDF。")
    check_outbound_allowed("https://www.ebi.ac.uk/europepmc/webservices/rest/search")
    async with httpx.AsyncClient(timeout=18, headers={"User-Agent": USER_AGENT}) as client:
        res = await client.get(
            "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
            params={"query": 'DOI:"' + doi + '" AND OPEN_ACCESS:Y', "format": "json", "pageSize": 3},
        )
        res.raise_for_status()
        for item in res.json().get("resultList", {}).get("result", []):
            pmc = item.get("pmcid") or ""
            if (
                _doi(item.get("doi")) == doi
                and re.fullmatch(r"PMC\d+", pmc)
                and item.get("isOpenAccess") == "Y"
                and item.get("hasPDF") == "Y"
            ):
                return "https://europepmc.org/articles/" + quote(pmc) + "?pdf=render"
    raise ValueError("公开索引未提供可读取的开放 PDF，请上传你有权使用的全文。")


async def download(url, limit=MAX_PDF):
    """Legacy fixed-origin downloader retained for backward compatibility with replication tests."""
    permitted = {"journal.r-project.org", "arxiv.org", "europepmc.org", "www.ebi.ac.uk", "raw.githubusercontent.com"}
    async with httpx.AsyncClient(timeout=30, follow_redirects=False, headers={"User-Agent": USER_AGENT}) as client:
        for _ in range(4):
            address = httpx.URL(url)
            if (
                address.scheme != "https"
                or address.host not in permitted
                or address.port not in (None, 443)
                or address.username
                or address.password
            ):
                raise ValueError("全文链接跳转到了未支持的站点，请直接上传 PDF。")
            async with client.stream("GET", address) as response:
                if response.is_redirect and response.headers.get("location"):
                    url = str(address.join(response.headers["location"]))
                    continue
                response.raise_for_status()
                chunks = bytearray()
                async for piece in response.aiter_bytes(65536):
                    if len(chunks) + len(piece) > limit:
                        raise ValueError("下载文件过大。")
                    chunks.extend(piece)
                return bytes(chunks)
    raise ValueError("全文跳转次数过多。")


def _is_disallowed_ip(addr: ipaddress.IPv4Address | ipaddress.IPv6Address) -> bool:
    return (
        addr.is_private
        or addr.is_loopback
        or addr.is_link_local
        or addr.is_multicast
        or addr.is_reserved
        or addr.is_unspecified
    )


def validate_public_http_url(url: str) -> str:
    """Validate that url is a public http/https URL safe against SSRF."""
    raw = str(url or "").strip()
    if not raw:
        raise ValueError("SSRF 拦截：URL 不能为空。")
    parsed = urlparse(raw)
    if parsed.scheme.lower() not in {"http", "https"}:
        raise ValueError(f"SSRF 拦截：禁止访问非 HTTP/HTTPS 协议 ({parsed.scheme or 'unknown'})。")
    if parsed.username or parsed.password:
        raise ValueError("SSRF 拦截：禁止在 URL 中携带认证凭据。")
    host = (parsed.hostname or "").strip().lower().rstrip(".")
    if not host:
        raise ValueError("SSRF 拦截：URL 缺少有效主机名。")
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
        raise ValueError(f"SSRF 拦截：禁止访问本地主机 ({host})。")
    # Check literal IP addresses before DNS lookup
    try:
        literal_ip = ipaddress.ip_address(host)
    except ValueError:
        literal_ip = None
    if literal_ip is not None:
        if _is_disallowed_ip(literal_ip):
            raise ValueError(f"SSRF 拦截：禁止访问回环/私有/链路本地地址 ({host})。")
        return raw
    # Resolve hostname and reject any private/loopback/link-local target
    try:
        infos = socket.getaddrinfo(host, None)
    except OSError as exc:
        raise ValueError(f"SSRF 拦截：无法解析主机名 ({host})。") from exc
    if not infos:
        raise ValueError(f"SSRF 拦截：主机名未解析出任何地址 ({host})。")
    for info in infos:
        ip_str = info[4][0]
        try:
            addr = ipaddress.ip_address(ip_str)
        except ValueError as exc:
            raise ValueError(f"SSRF 拦截：无效的目标 IP ({ip_str})。") from exc
        if _is_disallowed_ip(addr):
            raise ValueError(f"SSRF 拦截：域名 {host} 解析到受限地址 ({ip_str})。")
    return raw


def extract_europepmc_xml_text(xml_text: str) -> str:
    """Extract clean sectioned Markdown text from EuropePMC JATS fullTextXML."""
    if not (xml_text or "").strip():
        return ""
    root = ET.fromstring(xml_text)

    def _clean_el(el) -> str:
        return " ".join("".join(el.itertext()).split()) if el is not None else ""

    lines: list[str] = []
    title_el = root.find(".//article-title")
    title = _clean_el(title_el)
    if title:
        lines.append(f"# {title}")

    abstract_el = root.find(".//abstract")
    if abstract_el is not None:
        ab_paras = [_clean_el(p) for p in abstract_el.findall(".//p") if _clean_el(p)]
        ab_text = "\n\n".join(ab_paras) if ab_paras else _clean_el(abstract_el)
        if ab_text:
            lines.extend(["", "## Abstract", "", ab_text])

    body = root.find(".//body")
    if body is not None:
        def _walk_sec(node, depth: int = 2) -> None:
            sec_title = _clean_el(node.find("title"))
            if sec_title:
                lines.extend(["", f"{'#' * min(depth, 4)} {sec_title}", ""])
            for child in node:
                tag = child.tag.split("}")[-1].lower()
                if tag == "p":
                    para = _clean_el(child)
                    if para:
                        lines.extend([para, ""])
                elif tag == "sec":
                    _walk_sec(child, depth + 1)

        has_top_sec = False
        for child in body:
            tag = child.tag.split("}")[-1].lower()
            if tag == "sec":
                has_top_sec = True
                _walk_sec(child, 2)
            elif tag == "p":
                para = _clean_el(child)
                if para:
                    lines.extend([para, ""])
        if not has_top_sec and len("\n".join(lines)) < 80:
            raw_body = _clean_el(body)
            if raw_body:
                lines.extend(["", "## Body", "", raw_body])

    return "\n".join(lines).strip()


def _safe_stem(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9._-]+", "_", str(raw or "").strip()).strip("._-")
    return cleaned[:96] or "paper"


def _failure(error: str, resolved_url: str = "") -> dict[str, Any]:
    return {
        "ok": False,
        "path": None,
        "source_kind": "none",
        "pages": 0,
        "sha256": "",
        "resolved_url": resolved_url,
        "error": error,
    }


async def _fetch_public_bytes(
    client: httpx.AsyncClient,
    url: str,
    *,
    limit: int,
    max_redirects: int,
    accept: str,
) -> tuple[bytes, str, str]:
    current = url
    for _ in range(max_redirects + 1):
        await asyncio.to_thread(validate_public_http_url, current)
        async with client.stream("GET", current, headers={"User-Agent": USER_AGENT, "Accept": accept}) as response:
            if response.is_redirect and response.headers.get("location"):
                current = str(response.url.join(response.headers["location"]))
                continue
            response.raise_for_status()
            ctype = (response.headers.get("content-type") or "").lower()
            chunks = bytearray()
            async for piece in response.aiter_bytes(65536):
                if len(chunks) + len(piece) > limit:
                    raise ValueError(f"下载文件超过大小限制 ({limit} bytes)。")
                chunks.extend(piece)
            return bytes(chunks), str(response.url), ctype
    raise ValueError("重定向次数过多。")


async def _resolve_oa_candidates(
    client: httpx.AsyncClient,
    url_or_doi: str,
    *,
    unpaywall_email: str | None = None,
) -> tuple[list[tuple[str, str]], list[str]]:
    """Return ordered list of (kind, url) candidates where kind is 'pdf' or 'xml'."""
    raw = str(url_or_doi or "").strip()
    if not raw:
        return [], ["请输入有效的 DOI、arXiv 编号或 PDF URL。"]

    pdf_candidates: list[str] = []
    xml_candidates: list[str] = []
    notes: list[str] = []

    def _add_pdf(candidate: Any) -> None:
        link = str(candidate or "").strip()
        if link.lower().startswith(("http://", "https://")) and link not in pdf_candidates:
            pdf_candidates.append(link)

    def _add_xml(candidate: Any) -> None:
        link = str(candidate or "").strip()
        if link.lower().startswith(("http://", "https://")) and link not in xml_candidates:
            xml_candidates.append(link)

    # 1. arXiv ID or arXiv URL
    arxiv_id = extract_arxiv_id(raw)
    if arxiv_id:
        _add_pdf(f"https://arxiv.org/pdf/{arxiv_id}.pdf")
        return [("pdf", u) for u in pdf_candidates], notes

    # 2. DOI lookup (multi-channel: R Journal -> OpenAlex -> EuropePMC -> Unpaywall)
    doi = _doi(raw)
    if doi:
        rj = re.fullmatch(r"10\.32614/(rj-\d{4}-\d{3})", doi, re.I)
        if rj:
            ref = rj[1].upper()
            _add_pdf(f"https://journal.r-project.org/articles/{ref}/{ref}.pdf")

        # OpenAlex
        try:
            oa_url = f"https://api.openalex.org/works/https://doi.org/{quote(doi, safe='/')}"
            oa_resp = await client.get(oa_url, headers={"User-Agent": USER_AGENT})
            if oa_resp.status_code == 200:
                work = oa_resp.json()
                ids = work.get("ids") or {}
                for k in ("arxiv", "mag"):
                    if k == "arxiv" and ids.get(k):
                        aid = extract_arxiv_id(ids[k])
                        if aid:
                            _add_pdf(f"https://arxiv.org/pdf/{aid}.pdf")
                best_oa = work.get("best_oa_location") or {}
                primary = work.get("primary_location") or {}
                open_access = work.get("open_access") or {}
                _add_pdf(best_oa.get("pdf_url"))
                _add_pdf(primary.get("pdf_url"))
                _add_pdf(open_access.get("oa_url"))
            elif oa_resp.status_code != 404:
                notes.append(f"OpenAlex HTTP {oa_resp.status_code}")
        except Exception as exc:
            notes.append(f"OpenAlex lookup failed: {type(exc).__name__}")

        # EuropePMC (OA PDF + OA XML fallback)
        try:
            epmc_resp = await client.get(
                "https://www.ebi.ac.uk/europepmc/webservices/rest/search",
                params={"query": f'DOI:"{doi}"', "format": "json", "resultType": "core", "pageSize": 3},
                headers={"User-Agent": USER_AGENT},
            )
            if epmc_resp.status_code == 200:
                for item in epmc_resp.json().get("resultList", {}).get("result", []):
                    if _doi(item.get("doi")) != doi:
                        continue
                    pmc = str(item.get("pmcid") or "").strip().upper()
                    if re.fullmatch(r"PMC\d+", pmc) and (item.get("isOpenAccess") == "Y" or item.get("hasPDF") == "Y"):
                        _add_pdf(f"https://europepmc.org/articles/{quote(pmc)}?pdf=render")
                        _add_xml(f"https://www.ebi.ac.uk/europepmc/webservices/rest/{quote(pmc)}/fullTextXML")
                    for ft in (item.get("fullTextUrlList") or {}).get("fullTextUrl") or []:
                        if (
                            isinstance(ft, dict)
                            and str(ft.get("documentStyle") or "").lower() == "pdf"
                            and str(ft.get("availabilityCode") or "").upper() in {"OA", "F"}
                        ):
                            _add_pdf(ft.get("url"))
            else:
                notes.append(f"EuropePMC HTTP {epmc_resp.status_code}")
        except Exception as exc:
            notes.append(f"EuropePMC lookup failed: {type(exc).__name__}")

        # Unpaywall (only when email configured)
        email = (unpaywall_email if unpaywall_email is not None else os.environ.get("PROBELAB_UNPAYWALL_EMAIL", "")).strip()
        if email:
            try:
                up_url = f"https://api.unpaywall.org/v2/{quote(doi, safe='/')}?email={quote_plus(email)}"
                up_resp = await client.get(up_url, headers={"User-Agent": USER_AGENT})
                if up_resp.status_code == 200:
                    up_data = up_resp.json()
                    _add_pdf((up_data.get("best_oa_location") or {}).get("url_for_pdf"))
                    for loc in up_data.get("oa_locations") or []:
                        if isinstance(loc, dict):
                            _add_pdf(loc.get("url_for_pdf"))
                elif up_resp.status_code != 404:
                    notes.append(f"Unpaywall HTTP {up_resp.status_code}")
            except Exception as exc:
                notes.append(f"Unpaywall lookup failed: {type(exc).__name__}")

        ordered = [("pdf", u) for u in pdf_candidates] + [("xml", u) for u in xml_candidates]
        return ordered, notes

    # 3. Direct URL (will be SSRF-validated before fetching)
    return [("pdf", raw)], notes


async def download_academic_pdf(
    url_or_doi: str,
    dest_dir: str | Path,
    *,
    filename: str = "",
    limit: int = MAX_PDF,
    max_redirects: int = 6,
    unpaywall_email: str | None = None,
) -> dict[str, Any]:
    """Safely download an open-access academic PDF (or EuropePMC XML fallback).

    Enforces privacy.py local-only firewall, SSRF checks on every redirect hop,
    and %PDF- magic byte verification to reject HTML paywall pages masquerading as PDFs.
    """
    raw_input = str(url_or_doi or "").strip()
    if not raw_input:
        return _failure("请输入 DOI、arXiv 编号或 PDF URL。")

    # Privacy check FIRST (zero outbound requests in local_only mode).
    try:
        check_outbound_allowed("https://api.openalex.org/works")
    except Exception as exc:
        return _failure(str(exc))

    # If a direct non-DOI/non-arXiv URL is given, validate SSRF before creating any client request.
    if not _doi(raw_input) and not extract_arxiv_id(raw_input):
        try:
            await asyncio.to_thread(validate_public_http_url, raw_input)
        except ValueError as exc:
            return _failure(str(exc), resolved_url=raw_input)

    dest = Path(dest_dir).expanduser().resolve()
    dest.mkdir(parents=True, exist_ok=True)
    stem_base = _safe_stem(Path(filename).stem if filename else (extract_arxiv_id(raw_input) or _doi(raw_input) or hashlib.sha256(raw_input.encode("utf-8")).hexdigest()[:16]))

    errors: list[str] = []
    last_url = ""

    async with httpx.AsyncClient(timeout=30.0, follow_redirects=False, headers={"User-Agent": USER_AGENT}) as client:
        candidates, notes = await _resolve_oa_candidates(client, raw_input, unpaywall_email=unpaywall_email)
        errors.extend(notes)
        if not candidates:
            return _failure("; ".join(errors) or "未找到可用的开放获取全文链接。")

        for kind, url in candidates:
            last_url = url
            try:
                if kind == "pdf":
                    raw, final_url, ctype = await _fetch_public_bytes(
                        client,
                        url,
                        limit=limit,
                        max_redirects=max_redirects,
                        accept="application/pdf,application/octet-stream;q=0.9,*/*;q=0.5",
                    )
                    last_url = final_url
                    has_pdf_magic = b"%PDF-" in raw[:1024]
                    if not has_pdf_magic:
                        if "html" in ctype or raw.lstrip()[:15].lower().startswith((b"<!doctype", b"<html")):
                            raise ValueError("返回内容为 HTML/付费墙页面，并非有效 PDF（已拒收）。")
                        raise ValueError("响应缺少 %PDF- 文件头魔数，并非有效 PDF（已拒收）。")
                    reader = PdfReader(io.BytesIO(raw))
                    if reader.is_encrypted and not reader.decrypt(""):
                        raise ValueError("PDF 已加密，无法自动解析页数。")
                    page_count = len(reader.pages)
                    if not 1 <= page_count <= MAX_PAGES:
                        raise ValueError(f"PDF 页数 ({page_count}) 超出支持范围 (1-{MAX_PAGES})。")
                    out_path = (dest / f"{stem_base}.pdf").resolve()
                    out_path.relative_to(dest)
                    out_path.write_bytes(raw)
                    return {
                        "ok": True,
                        "path": str(out_path),
                        "source_kind": "pdf",
                        "pages": page_count,
                        "sha256": checksum(raw),
                        "resolved_url": final_url,
                        "error": "",
                    }

                # XML fallback (EuropePMC OA fullTextXML)
                raw_xml, final_url, _ = await _fetch_public_bytes(
                    client,
                    url,
                    limit=limit,
                    max_redirects=max_redirects,
                    accept="application/xml,text/xml;q=0.9,*/*;q=0.5",
                )
                last_url = final_url
                md_text = extract_europepmc_xml_text(raw_xml.decode("utf-8", errors="replace"))
                if len(md_text) < 80:
                    raise ValueError("EuropePMC XML 正文内容过短。")
                md_bytes = md_text.encode("utf-8")
                out_path = (dest / f"{stem_base}.md").resolve()
                out_path.relative_to(dest)
                out_path.write_bytes(md_bytes)
                return {
                    "ok": True,
                    "path": str(out_path),
                    "source_kind": "xml",
                    "pages": 0,
                    "sha256": checksum(md_bytes),
                    "resolved_url": final_url,
                    "error": "",
                }
            except Exception as exc:
                errors.append(f"{kind}:{type(exc).__name__ if isinstance(exc, httpx.HTTPError) else str(exc)}")

    return _failure("; ".join(errors) or "所有开放获取通道均未取得有效全文。", resolved_url=last_url)


def locate(pages, query, focus=0):
    """Score physical pages, then retain an anchored window, not a generated citation."""
    if focus > len(pages):
        raise ValueError("指定页码超出 PDF 范围。")
    words = list(dict.fromkeys(re.findall(r"[\w]{2,}(?:\.\d+)?", normalize(query).casefold())))[:20]
    windows = []
    for page in pages:
        if focus and page["page"] != focus:
            continue
        text = page["text"]
        if not text:
            continue
        lower = text.casefold()
        hits = [(lower.find(word), min(lower.count(word), 5)) for word in words if word in lower]
        score = sum(5 + n for pos, n in hits)
        offset = lower.find(normalize(query).casefold()) if query else 0
        if offset >= 0 and query:
            score += 1000
        if offset < 0:
            offset = min((pos for pos, n in hits), default=0)
        begin = max(0, offset - 100)
        if score or not query or focus:
            windows.append({"page": page["page"], "offset": begin, "score": score, "text": text[begin : begin + 330]})
    return sorted(windows, key=lambda x: (-x["score"], x["page"]))[:6]
