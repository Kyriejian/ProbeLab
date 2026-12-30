"""Federated, provenance-preserving bibliographic search with full abstracts and citation snowballing."""
from __future__ import annotations

import asyncio
import datetime as dt
import html
import json
import os
import re
from typing import Any
from urllib.parse import quote, quote_plus, unquote

import httpx
from defusedxml import ElementTree as ET

USER_AGENT = "ProbeLab/1.1 (+https://github.com/Kyriejian/ProbeLab)"
MAX_ABSTRACT_CHARS = 8000
MAX_LIMIT = 50
MAX_REFERENCED_WORKS = 40

SOURCES = {
    "OpenAlex": "openalex",
    "arXiv": "arxiv",
    "PubMed": "pubmed",
    "Crossref": "crossref",
    "EuropePMC": "europepmc",
    "Semantic Scholar": "semantic_scholar",
}
DEFAULT_SOURCES = ("OpenAlex", "arXiv", "PubMed", "Crossref", "EuropePMC")

_ARXIV_ID_RE = re.compile(
    r"(?:https?://arxiv\.org/(?:abs|pdf)/|arxiv:\s*)?(\d{4}\.\d{4,5}(?:v\d+)?)(?:\.pdf)?",
    re.I,
)
_OPENALEX_ID_RE = re.compile(r"(?:https?://openalex\.org/)?(W\d+)", re.I)


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())


def _clean_abstract(value: Any) -> str:
    """Normalize abstract text while preserving single newlines between structured sections."""
    raw = html.unescape(str(value or ""))
    raw = raw.replace("\r\n", "\n").replace("\r", "\n")
    lines = [" ".join(line.split()) for line in raw.split("\n")]
    return "\n".join(line for line in lines if line)


def _strip_xml_tags(raw: str) -> str:
    text = str(raw or "")
    text = re.sub(r"</?(?:jats:)?(?:p|sec|title|br)\b[^>]*>", "\n", text, flags=re.I)
    text = re.sub(r"<[^>]+>", " ", text)
    return _clean_abstract(text)


def _doi(raw: str) -> str:
    value = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", _text(raw), flags=re.I)
    return unquote(value).lower() if re.fullmatch(r"10\.\d{4,9}/\S+", value) else ""


def _valid_http_url(raw: Any) -> str:
    link = _text(raw)
    return link if re.fullmatch(r"https?://[^\s<>\"']+", link) else ""


def extract_arxiv_id(raw: Any) -> str:
    text = _text(raw)
    if not text:
        return ""
    match = _ARXIV_ID_RE.fullmatch(text)
    if match:
        return match[1]
    # Also handle URLs containing /abs/<id> or /pdf/<id> with query/fragment or trailing slash
    match = re.search(r"arxiv\.org/(?:abs|pdf)/(\d{4}\.\d{4,5}(?:v\d+)?)(?:\.pdf)?", text, re.I)
    return match[1] if match else ""


def _base_arxiv_id(raw: Any) -> str:
    aid = extract_arxiv_id(raw)
    return re.sub(r"v\d+$", "", aid, flags=re.I).lower() if aid else ""


def normalize_openalex_id(raw: Any) -> str:
    match = _OPENALEX_ID_RE.search(_text(raw))
    return match[1].upper() if match else ""


def check_outbound_allowed(target_url: str) -> None:
    """Enforce privacy.py local-only hard firewall before any outbound retrieval request."""
    from ..config import load_config
    from . import privacy

    cfg = load_config()
    privacy.check_endpoint_allowed(target_url, cfg.privacy, model_name="literature_retrieval")


def reconstruct_openalex_abstract(inverted_index: dict[str, Any] | None) -> str:
    """Reconstruct full plaintext abstract from OpenAlex abstract_inverted_index."""
    if not isinstance(inverted_index, dict) or not inverted_index:
        return ""
    positioned: list[tuple[int, int, str]] = []
    seq = 0
    for word, positions in inverted_index.items():
        if not isinstance(positions, (list, tuple)):
            continue
        token = str(word or "")
        for pos in positions:
            if isinstance(pos, int) and not isinstance(pos, bool) and pos >= 0:
                positioned.append((pos, seq, token))
                seq += 1
    if not positioned:
        return ""
    positioned.sort(key=lambda item: (item[0], item[1]))
    return _text(" ".join(token for _, _, token in positioned))


def extract_openalex_work(work: dict[str, Any]) -> dict[str, Any]:
    """Extract rich provenance and full abstract from an OpenAlex work JSON object."""
    best_oa = work.get("best_oa_location") or {}
    primary = work.get("primary_location") or {}
    src = primary.get("source") or {}
    bib = work.get("biblio") or {}
    open_access = work.get("open_access") or {}
    ids = work.get("ids") or {}

    pages = "-".join(dict.fromkeys(str(bib[k]) for k in ("first_page", "last_page") if bib.get(k)))
    authors = [
        _text((a.get("author") or {}).get("display_name", ""))
        for a in (work.get("authorships") or [])[:10]
        if (a.get("author") or {}).get("display_name")
    ]
    abstract = reconstruct_openalex_abstract(work.get("abstract_inverted_index"))
    oa_pdf_url = (
        _valid_http_url(best_oa.get("pdf_url"))
        or _valid_http_url(primary.get("pdf_url"))
        or _valid_http_url(open_access.get("oa_url"))
    )
    ref_works = [
        str(x).strip()
        for x in (work.get("referenced_works") or [])
        if str(x).strip()
    ][:MAX_REFERENCED_WORKS]
    openalex_id = normalize_openalex_id(work.get("id") or ids.get("openalex"))
    pmid_raw = str(ids.get("pmid") or "").strip()
    pmid_match = re.search(r"(\d+)$", pmid_raw)
    pmcid_raw = str(ids.get("pmcid") or "").strip()
    pmcid_match = re.search(r"(PMC\d+)", pmcid_raw, re.I)

    return {
        "title": work.get("title") or "",
        "year": work.get("publication_year"),
        "cited_by_count": work.get("cited_by_count"),
        "venue": src.get("display_name") or "",
        "volume": bib.get("volume"),
        "issue": bib.get("issue"),
        "pages": pages,
        "type": work.get("type"),
        "retracted": work.get("is_retracted") is True,
        "doi": work.get("doi") or ids.get("doi") or "",
        "url": work.get("id") or "",
        "openalex_id": openalex_id,
        "pmid": pmid_match[1] if pmid_match else "",
        "pmcid": pmcid_match[1].upper() if pmcid_match else "",
        "oa_pdf_url": oa_pdf_url,
        "oa_pdf": oa_pdf_url,
        "cited_by_api_url": _valid_http_url(work.get("cited_by_api_url")),
        "referenced_works": ref_works,
        "abstract": abstract,
        "abstract_available": bool(abstract),
        "authors": authors,
    }


def parse_pubmed_efetch_xml(xml_text: str) -> list[dict[str, Any]]:
    """Parse PubMed efetch XML preserving full structured abstracts, DOI, and PMC ID."""
    if not (xml_text or "").strip():
        return []
    root = ET.fromstring(xml_text)
    papers: list[dict[str, Any]] = []
    for article_node in root.findall(".//PubmedArticle"):
        citation = article_node.find("MedlineCitation")
        if citation is None:
            continue
        pmid = _text(citation.findtext("PMID"))
        article = citation.find("Article")
        if article is None:
            continue

        title_el = article.find("ArticleTitle")
        title = _text("".join(title_el.itertext())) if title_el is not None else ""

        abstract_parts: list[str] = []
        for ab_el in article.findall("./Abstract/AbstractText"):
            sec_text = _text("".join(ab_el.itertext()))
            if not sec_text:
                continue
            label = _text(ab_el.attrib.get("Label") or ab_el.attrib.get("NlmCategory"))
            if label:
                label = label.rstrip(":")
                abstract_parts.append(f"{label}: {sec_text}")
            else:
                abstract_parts.append(sec_text)
        abstract = "\n".join(abstract_parts)

        authors: list[str] = []
        for au in article.findall("./AuthorList/Author")[:10]:
            collective = _text(au.findtext("CollectiveName"))
            if collective:
                authors.append(collective)
                continue
            fore = _text(au.findtext("ForeName"))
            last = _text(au.findtext("LastName"))
            full = _text(f"{fore} {last}")
            if full:
                authors.append(full)

        journal_el = article.find("Journal")
        journal = ""
        volume = None
        issue = None
        pubdate = ""
        if journal_el is not None:
            journal = _text(journal_el.findtext("Title") or journal_el.findtext("ISOAbbreviation"))
            ji = journal_el.find("JournalIssue")
            if ji is not None:
                volume = _text(ji.findtext("Volume")) or None
                issue = _text(ji.findtext("Issue")) or None
                pd = ji.find("PubDate")
                if pd is not None:
                    year_txt = _text(pd.findtext("Year"))
                    month_txt = _text(pd.findtext("Month"))
                    day_txt = _text(pd.findtext("Day"))
                    pubdate = _text(" ".join(filter(None, [year_txt, month_txt, day_txt]))) or _text(pd.findtext("MedlineDate"))
        if not pubdate:
            ad = article.find("ArticleDate")
            if ad is not None:
                pubdate = _text("-".join(filter(None, [ad.findtext("Year"), ad.findtext("Month"), ad.findtext("Day")])))

        pages = _text(article.findtext("./Pagination/MedlinePgn")) or None

        doi = ""
        pmcid = ""
        for aid in article_node.findall("./PubmedData/ArticleIdList/ArticleId"):
            kind = (aid.attrib.get("IdType") or "").lower()
            val = _text(aid.text)
            if kind == "doi" and not doi:
                doi = _doi(val) or val
            elif kind == "pmc" and not pmcid:
                if re.fullmatch(r"PMC\d+", val, re.I):
                    pmcid = val.upper()

        oa_pdf_url = f"https://europepmc.org/articles/{pmcid}?pdf=render" if pmcid else ""
        papers.append(
            {
                "pmid": pmid,
                "pmcid": pmcid,
                "doi": doi,
                "title": title,
                "journal": journal,
                "venue": journal,
                "pubdate": pubdate,
                "volume": volume,
                "issue": issue,
                "pages": pages,
                "authors": authors,
                "abstract": abstract,
                "abstract_available": bool(abstract),
                "oa_pdf_url": oa_pdf_url,
                "url": f"https://pubmed.ncbi.nlm.nih.gov/{pmid}/" if pmid else "",
            }
        )
    return papers


def parse_europepmc_result(item: dict[str, Any]) -> dict[str, Any]:
    """Normalize a single EuropePMC REST core result entry."""
    raw_authors = (item.get("authorList") or {}).get("author") or []
    authors: list[str] = []
    for a in raw_authors[:10]:
        if not isinstance(a, dict):
            continue
        name = _text(a.get("fullName") or a.get("collectiveName") or f"{a.get('firstName', '')} {a.get('lastName', '')}")
        if name:
            authors.append(name)
    if not authors and item.get("authorString"):
        authors = [_text(x) for x in str(item["authorString"]).split(",")[:10] if _text(x)]

    ji = item.get("journalInfo") or {}
    journal = (ji.get("journal") or {}).get("title") or item.get("journalTitle") or ""
    pmcid_raw = _text(item.get("pmcid"))
    pmcid = pmcid_raw.upper() if re.fullmatch(r"PMC\d+", pmcid_raw, re.I) else ""
    pmid = _text(item.get("pmid"))
    doi = _doi(item.get("doi"))

    oa_pdf_url = ""
    fallback_url = ""
    for entry in (item.get("fullTextUrlList") or {}).get("fullTextUrl") or []:
        if not isinstance(entry, dict):
            continue
        candidate = _valid_http_url(entry.get("url"))
        if not candidate:
            continue
        if not fallback_url:
            fallback_url = candidate
        style = _text(entry.get("documentStyle")).lower()
        avail = _text(entry.get("availabilityCode")).upper()
        if style == "pdf" and avail in {"OA", "F"} and not oa_pdf_url:
            oa_pdf_url = candidate
    if not oa_pdf_url and pmcid and item.get("isOpenAccess") == "Y" and item.get("hasPDF") == "Y":
        oa_pdf_url = f"https://europepmc.org/articles/{pmcid}?pdf=render"

    abstract = _strip_xml_tags(item.get("abstractText") or "")
    url = (
        f"https://doi.org/{quote(doi, safe='/')}" if doi
        else f"https://europepmc.org/article/PMC/{pmcid}" if pmcid
        else f"https://europepmc.org/article/MED/{pmid}" if pmid
        else fallback_url
    )
    return {
        "title": _strip_xml_tags(item.get("title") or ""),
        "year": item.get("pubYear") or item.get("firstPublicationDate"),
        "authors": authors,
        "doi": doi,
        "pmid": pmid,
        "pmcid": pmcid,
        "venue": _text(journal),
        "volume": ji.get("volume"),
        "issue": ji.get("issue"),
        "pages": item.get("pageInfo"),
        "cited_by_count": item.get("citedByCount"),
        "abstract": abstract,
        "abstract_available": bool(abstract),
        "oa_pdf_url": oa_pdf_url,
        "url": url,
    }


def parse_semantic_scholar_paper(item: dict[str, Any]) -> dict[str, Any]:
    """Normalize a single Semantic Scholar Graph API paper object."""
    ext = item.get("externalIds") or {}
    oa = item.get("openAccessPdf") or {}
    pub_venue = item.get("publicationVenue") or {}
    authors = [
        _text(a.get("name"))
        for a in (item.get("authors") or [])[:10]
        if isinstance(a, dict) and _text(a.get("name"))
    ]
    abstract = _clean_abstract(item.get("abstract") or "")
    oa_pdf_url = _valid_http_url(oa.get("url"))
    doi = _doi(ext.get("DOI"))
    arxiv_id = extract_arxiv_id(ext.get("ArXiv"))
    if not oa_pdf_url and arxiv_id:
        oa_pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"
    return {
        "title": _text(item.get("title")),
        "year": item.get("year"),
        "authors": authors,
        "doi": doi,
        "arxiv_id": arxiv_id,
        "pmid": _text(ext.get("PubMed")),
        "pmcid": _text(ext.get("PubMedCentral")).upper() if ext.get("PubMedCentral") else "",
        "venue": _text(item.get("venue") or pub_venue.get("name")),
        "cited_by_count": item.get("citationCount"),
        "abstract": abstract,
        "abstract_available": bool(abstract),
        "oa_pdf_url": oa_pdf_url,
        "url": _valid_http_url(item.get("url")),
    }


def crossref_fields(row: dict) -> dict:
    def updates(key):
        items = []
        for notice in row.get(key) or []:
            if not isinstance(notice, dict):
                continue
            doi = _doi(notice.get("DOI") or notice.get("doi"))
            kind = _text(notice.get("type")).casefold()
            if kind in {
                "correction", "erratum", "corrigendum", "retraction", "withdrawal",
                "expression_of_concern", "expression-of-concern", "partial_retraction",
                "partial-retraction", "removal", "addendum", "update",
            }:
                items.append({"type": kind, "doi": doi})
        return items

    abstract = _strip_xml_tags(row.get("abstract") or "")[:MAX_ABSTRACT_CHARS]
    return {
        "volume": row.get("volume"),
        "issue": row.get("issue"),
        "pages": row.get("page"),
        "updated_by": updates("updated-by"),
        "update_to": updates("update-to"),
        "type": row.get("type"),
        "abstract_available": bool(abstract),
        "abstract": abstract,
    }


async def crossref(query: str, limit: int, year: int | None) -> list[dict]:
    url = "https://api.crossref.org/works"
    check_outbound_allowed(url)
    params: dict[str, Any] = {"query.bibliographic": query, "rows": max(1, min(MAX_LIMIT, int(limit)))}
    if year:
        params["filter"] = f"from-pub-date:{year}-01-01"
    async with httpx.AsyncClient(timeout=18, headers={"User-Agent": USER_AGENT}) as client:
        res = await client.get(url, params=params)
        res.raise_for_status()
        rows = res.json()["message"]["items"]
    return [
        {
            "title": (r.get("title") or [""])[0],
            "doi": r.get("DOI"),
            "year": ((r.get("published") or {}).get("date-parts") or [[None]])[0][0],
            "authors": [
                _text(f"{a.get('given', '')} {a.get('family') or a.get('name', '')}")
                for a in r.get("author", [])[:10]
            ],
            "venue": (r.get("container-title") or [""])[0],
            **crossref_fields(r),
            "cited_by_count": r.get("is-referenced-by-count"),
            "url": r.get("URL") or "",
        }
        for r in rows
    ]


def normalize(raw: dict, source: str) -> dict:
    year = re.search(r"\b(?:19|20)\d{2}\b", _text(raw.get("year") or raw.get("published") or raw.get("pubdate")))
    doi = _doi(raw.get("doi"))
    link = _valid_http_url(raw.get("url"))
    if doi:
        link = "https://doi.org/" + quote(doi, safe="/")
    abstract = _clean_abstract(raw.get("abstract"))[:MAX_ABSTRACT_CHARS]
    oa_pdf_url = _valid_http_url(raw.get("oa_pdf_url") or raw.get("oa_pdf") or raw.get("pdf_url"))
    arxiv_id = extract_arxiv_id(
        raw.get("arxiv_id") or (raw.get("url") if source == "arXiv" else "") or oa_pdf_url
    )
    if not oa_pdf_url and arxiv_id:
        oa_pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf"
    pmid_raw = _text(raw.get("pmid"))
    pmid = pmid_raw if re.fullmatch(r"\d+", pmid_raw) else ""
    pmcid_raw = _text(raw.get("pmcid"))
    pmcid = pmcid_raw.upper() if re.fullmatch(r"PMC\d+", pmcid_raw, re.I) else ""
    refs = [str(x).strip() for x in (raw.get("referenced_works") or []) if str(x).strip()][:MAX_REFERENCED_WORKS]
    citations = raw.get("cited_by_count", raw.get("is_referenced_by_count", raw.get("citations")))
    abstract_available = raw.get("abstract_available")
    if abstract_available is None:
        abstract_available = bool(abstract)
    elif abstract:
        abstract_available = True
    return {
        "title": _text(raw.get("title")),
        "year": int(year[0]) if year else None,
        "authors": [_text(a) for a in raw.get("authors") or [] if _text(a)],
        "doi": doi,
        "url": link,
        "venue": _text(raw.get("venue") or raw.get("journal")),
        "abstract": abstract,
        "sources": [source],
        "citations": citations,
        "retracted": raw.get("retracted") is True,
        "openalex_id": normalize_openalex_id(raw.get("openalex_id")),
        "arxiv_id": arxiv_id,
        "pmid": pmid,
        "pmcid": pmcid,
        "oa_pdf_url": oa_pdf_url,
        "cited_by_api_url": _valid_http_url(raw.get("cited_by_api_url")),
        "referenced_works": refs,
        "abstract_available": bool(abstract_available),
        **{k: raw.get(k) for k in ("volume", "issue", "pages", "type", "updated_by", "update_to")},
    }


def _pdf_url_score(url: str) -> int:
    if not url:
        return 0
    low = url.lower()
    if "arxiv.org/pdf/" in low or low.endswith(".pdf") or "pdf=render" in low:
        return 3
    if "europepmc.org/articles/pmc" in low or "pmc.ncbi.nlm.nih.gov" in low:
        return 2
    return 1


def _same_paper(old: dict, paper: dict, old_name: str, name: str) -> bool:
    if old.get("doi") and paper.get("doi"):
        return old["doi"] == paper["doi"]
    old_arxiv = _base_arxiv_id(old.get("arxiv_id"))
    new_arxiv = _base_arxiv_id(paper.get("arxiv_id"))
    if old_arxiv and new_arxiv:
        return old_arxiv == new_arxiv
    if old.get("pmid") and paper.get("pmid"):
        return old["pmid"] == paper["pmid"]
    if name != old_name:
        return False
    if old.get("year") and paper.get("year") and old["year"] != paper["year"]:
        return False
    return True


def merge_papers(rows: list[dict]) -> list[dict]:
    """Deduplicate across sources keeping longest abstract, best OA PDF URL, and highest citation count."""
    unique: list[dict] = []
    unique_names: list[str] = []
    for raw_paper in rows:
        paper = dict(raw_paper)
        name = re.sub(r"[\W_]+", "", str(paper.get("title") or "").casefold())
        if not name:
            continue
        for old, old_name in zip(unique, unique_names):
            if not _same_paper(old, paper, old_name, name):
                continue
            if paper.get("doi") and not old.get("doi"):
                old["doi"] = paper["doi"]
                if paper.get("url"):
                    old["url"] = paper["url"]
            old["retracted"] = bool(old.get("retracted") or paper.get("retracted"))

            # Prefer the longest non-empty abstract
            if len(str(paper.get("abstract") or "")) > len(str(old.get("abstract") or "")):
                old["abstract"] = paper["abstract"]
            old["abstract_available"] = bool(old.get("abstract_available") or paper.get("abstract_available") or old.get("abstract"))

            # Prefer higher-quality OA PDF link
            if _pdf_url_score(str(paper.get("oa_pdf_url") or "")) > _pdf_url_score(str(old.get("oa_pdf_url") or "")):
                old["oa_pdf_url"] = paper["oa_pdf_url"]

            # Prefer higher citation count when numeric
            old_cit = old.get("citations")
            new_cit = paper.get("citations")
            if isinstance(new_cit, int) and not isinstance(new_cit, bool):
                if not isinstance(old_cit, int) or isinstance(old_cit, bool) or new_cit > old_cit:
                    old["citations"] = new_cit

            # Prefer richer author / reference lists
            if len(paper.get("authors") or []) > len(old.get("authors") or []):
                old["authors"] = list(paper["authors"])
            if len(paper.get("referenced_works") or []) > len(old.get("referenced_works") or []):
                old["referenced_works"] = list(paper["referenced_works"])[:MAX_REFERENCED_WORKS]

            # Fill any remaining empty fields
            for key, value in paper.items():
                if key in {"sources", "abstract", "abstract_available", "oa_pdf_url", "citations", "authors", "referenced_works", "retracted"}:
                    continue
                if old.get(key) in (None, "", []):
                    old[key] = value

            old["sources"] = list(dict.fromkeys(list(old.get("sources") or []) + list(paper.get("sources") or [])))
            break
        else:
            unique.append(paper)
            unique_names.append(name)
    return unique


def evidence_excerpt(result: dict) -> str:
    """Keep list position distinct from bibliographic issue numbers."""
    papers = result.get("papers") or []
    lines = [f"检索 {result.get('query', '')[:100]} · {result.get('retrieved', '')} · {len(papers)} 项，序号仅指检索位置。"]
    for idx, paper in enumerate(papers, 1):
        authors = paper.get("authors") or []
        lines.append(
            f"序号{idx} | {paper.get('title', '')[:105]} | {paper.get('doi') or paper.get('url', '')[:80]} | "
            f"{authors[0] if authors else '—'} | {paper.get('year')} | {paper.get('venue', '')[:55]} | "
            f"卷{paper.get('volume')} 期{paper.get('issue')} 页{paper.get('pages')} | "
            f"{','.join(paper.get('sources', []))} 被引{paper.get('citations')}"
        )
    return "\n".join(lines)


async def search(executor, args: dict) -> dict:
    query = _text(args.get("query"))
    if not 1 <= len(query) <= 400:
        raise ValueError("请输入 1–400 字的文献关键词或 DOI。")
    limit = max(1, min(MAX_LIMIT, int(args.get("limit") or 8)))
    since = int(args.get("from_year") or 0) or None
    requested_sources = args.get("sources")
    if requested_sources:
        sources = list(dict.fromkeys(requested_sources))
    else:
        default = list(DEFAULT_SOURCES)
        if os.environ.get("S2_API_KEY"):
            default.append("Semantic Scholar")
        sources = default
    if any(name not in SOURCES for name in sources):
        raise ValueError("未知文献来源")
    doi = _doi(query)
    if doi:
        if "Crossref" not in sources:
            raise ValueError("直接查询 DOI 需要选择 Crossref。")
        sources = ["Crossref"]
        since = None

    # Enforce privacy local-only firewall BEFORE issuing any outbound HTTP request.
    check_outbound_allowed("https://api.openalex.org/works")

    async def fetch(name: str):
        if doi:
            return [json.loads(await executor._tool_resolve_doi({"doi": doi}))]
        if name == "Crossref":
            return await crossref(query, limit, since)
        method = getattr(executor, "_tool_search_" + SOURCES[name])
        result = await method({"query": query, "max_results": limit, "from_year": since})
        return json.loads(result)["papers"]

    async def collect(name: str):
        try:
            batch = await asyncio.wait_for(fetch(name), timeout=28)
            papers = [normalize(r, name) for r in batch]
            return [p for p in papers if not since or (p["year"] or 0) >= since], None
        except httpx.HTTPStatusError as exc:
            status = exc.response.status_code
            if name == "Semantic Scholar" and status == 429:
                return [], "HTTP 429 (rate limited)"
            return [], f"HTTP {status}"
        except (asyncio.TimeoutError, httpx.TimeoutException):
            return [], "请求超时"
        except Exception as exc:
            if type(exc).__name__ == "PrivacyBlockedError":
                raise
            return [], type(exc).__name__

    batches = await asyncio.gather(*(collect(name) for name in sources))
    counts: dict[str, int] = {}
    errors: dict[str, str] = {}
    warnings: list[str] = []
    papers: list[dict] = []
    for source, (items, error) in zip(sources, batches):
        if error:
            errors[source] = error
            warnings.append(f"{source}: {error}")
        else:
            counts[source] = len(items)
            papers.extend(items)
    records = merge_papers(papers)
    for i, record in enumerate(records, 1):
        record["number"] = i
    return {
        "query": query,
        "from_year": since,
        "retrieved": dt.datetime.now(dt.timezone.utc).isoformat(),
        "counts": counts,
        "errors": errors,
        "warnings": warnings,
        "papers": records,
    }


async def expand_citations(identifier: str, direction: str = "both", limit: int = 20) -> dict[str, Any]:
    """Bidirectional citation snowballing via OpenAlex (backward references + forward citations)."""
    raw_id = _text(identifier)
    if not raw_id:
        raise ValueError("请输入种子论文的 DOI、OpenAlex ID 或标题片段。")
    mode = _text(direction).lower() or "both"
    if mode not in {"both", "backward", "forward"}:
        raise ValueError("direction 仅支持 both / backward / forward。")
    cap = max(1, min(MAX_LIMIT, int(limit or 20)))

    # Enforce privacy local-only firewall BEFORE issuing any outbound HTTP request.
    check_outbound_allowed("https://api.openalex.org/works")

    warnings: list[str] = []
    headers = {"User-Agent": USER_AGENT}
    seed_raw: dict[str, Any] | None = None

    async with httpx.AsyncClient(timeout=25.0, headers=headers, follow_redirects=True) as client:
        doi = _doi(raw_id)
        oa_id = normalize_openalex_id(raw_id)
        try:
            if doi:
                resp = await client.get(f"https://api.openalex.org/works/https://doi.org/{quote(doi, safe='/')}")
                if resp.status_code == 404:
                    warnings.append(f"OpenAlex 未找到 DOI 对应种子论文：{doi}")
                else:
                    resp.raise_for_status()
                    seed_raw = resp.json()
            elif oa_id and re.fullmatch(r"(?:https?://openalex\.org/)?W\d+", raw_id, re.I):
                resp = await client.get(f"https://api.openalex.org/works/{oa_id}")
                if resp.status_code == 404:
                    warnings.append(f"OpenAlex 未找到 ID 对应种子论文：{oa_id}")
                else:
                    resp.raise_for_status()
                    seed_raw = resp.json()
            else:
                resp = await client.get(
                    "https://api.openalex.org/works",
                    params={"search": raw_id, "per-page": 3},
                )
                resp.raise_for_status()
                results = resp.json().get("results") or []
                if results:
                    norm_q = re.sub(r"[\W_]+", "", raw_id.casefold())
                    exact = next(
                        (w for w in results if re.sub(r"[\W_]+", "", _text(w.get("title")).casefold()) == norm_q),
                        None,
                    )
                    seed_raw = exact or results[0]
                else:
                    warnings.append(f"OpenAlex 未检索到匹配种子论文：{raw_id[:80]}")
        except httpx.HTTPStatusError as exc:
            return {
                "ok": False,
                "seed": None,
                "direction": mode,
                "references": [],
                "cited_by": [],
                "items": [],
                "warnings": [*warnings, f"OpenAlex 种子查询失败：HTTP {exc.response.status_code}"],
            }
        except (httpx.TimeoutException, httpx.RequestError) as exc:
            return {
                "ok": False,
                "seed": None,
                "direction": mode,
                "references": [],
                "cited_by": [],
                "items": [],
                "warnings": [*warnings, f"OpenAlex 种子查询网络异常：{type(exc).__name__}"],
            }

        if not isinstance(seed_raw, dict) or not seed_raw.get("id"):
            return {
                "ok": False,
                "seed": None,
                "direction": mode,
                "references": [],
                "cited_by": [],
                "items": [],
                "warnings": warnings or ["未命中种子论文。"],
            }

        seed = normalize(extract_openalex_work(seed_raw), "OpenAlex")
        seed_oa_id = seed.get("openalex_id") or normalize_openalex_id(seed_raw.get("id"))
        references: list[dict[str, Any]] = []
        cited_by: list[dict[str, Any]] = []

        # Backward snowballing: fetch metadata + full abstracts for referenced_works
        if mode in {"backward", "both"}:
            ref_ids: list[str] = []
            for ref in seed_raw.get("referenced_works") or []:
                rid = normalize_openalex_id(ref)
                if rid and rid not in ref_ids:
                    ref_ids.append(rid)
                if len(ref_ids) >= min(cap, MAX_REFERENCED_WORKS):
                    break
            if not ref_ids:
                warnings.append("种子论文未在 OpenAlex 提供 referenced_works 列表。")
            else:
                for start in range(0, len(ref_ids), 25):
                    chunk = ref_ids[start : start + 25]
                    try:
                        r_resp = await client.get(
                            "https://api.openalex.org/works",
                            params={"filter": f"openalex:{'|'.join(chunk)}", "per-page": len(chunk)},
                        )
                        r_resp.raise_for_status()
                        for w in r_resp.json().get("results") or []:
                            item = normalize(extract_openalex_work(w), "OpenAlex")
                            item["relation"] = "reference"
                            references.append(item)
                    except httpx.HTTPStatusError as exc:
                        warnings.append(f"后向参考文献批次查询失败：HTTP {exc.response.status_code}")
                    except (httpx.TimeoutException, httpx.RequestError) as exc:
                        warnings.append(f"后向参考文献查询网络异常：{type(exc).__name__}")

        # Forward snowballing: papers citing the seed sorted by cited_by_count desc
        if mode in {"forward", "both"}:
            if not seed_oa_id:
                warnings.append("种子论文缺少有效 OpenAlex ID，无法执行前向施引扩展。")
            else:
                try:
                    c_resp = await client.get(
                        "https://api.openalex.org/works",
                        params={
                            "filter": f"cites:{seed_oa_id}",
                            "sort": "cited_by_count:desc",
                            "per-page": cap,
                        },
                    )
                    c_resp.raise_for_status()
                    for w in c_resp.json().get("results") or []:
                        item = normalize(extract_openalex_work(w), "OpenAlex")
                        item["relation"] = "cited_by"
                        cited_by.append(item)
                except httpx.HTTPStatusError as exc:
                    warnings.append(f"前向施引文献查询失败：HTTP {exc.response.status_code}")
                except (httpx.TimeoutException, httpx.RequestError) as exc:
                    warnings.append(f"前向施引文献查询网络异常：{type(exc).__name__}")

    items = merge_papers([*references, *cited_by])
    for idx, item in enumerate(items, 1):
        item["number"] = idx
    return {
        "ok": True,
        "seed": seed,
        "direction": mode,
        "references": references,
        "cited_by": cited_by,
        "items": items,
        "warnings": warnings,
    }


def _escape_tex(value: str) -> str:
    return re.sub(
        r"[\\{}%$#&_~^]",
        lambda m: {"\\": r"\textbackslash{}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"}.get(
            m[0], "\\" + m[0]
        ),
        str(value),
    )


def bibliography(papers: list[dict]) -> str:
    entries = []
    for p in papers:
        fields = {
            "title": p["title"],
            "author": " and ".join(p["authors"]),
            "year": p["year"],
            "journal": p["venue"],
            "doi": p["doi"],
            "url": p["url"],
        }
        fields.update(volume=p.get("volume"), number=p.get("issue"), pages=p.get("pages"))
        lines = [f"  {k} = {{{_escape_tex(v)}}}" for k, v in fields.items() if v]
        kind = "article" if p.get("type") == "journal-article" and p["venue"] else "misc"
        entries.append(f"@{kind}{{ref{p['number']},\n" + ",\n".join(lines) + "\n}")
    return "\n\n".join(entries) + "\n"


def report(result: dict) -> str:
    lines = [
        "# 文献检索记录",
        "",
        result["query"],
        "",
        result["retrieved"],
        "",
        "以下为数据库题录，未核验全文。不同来源可能只提供前几位作者，投稿前请复核。",
        "",
    ]
    for source, err in (result.get("errors") or {}).items():
        lines.append(f"- {source} 未完成 ({err})")
    for warn in result.get("warnings") or []:
        if not any(warn.startswith(f"{src}:") for src in (result.get("errors") or {})):
            lines.append(f"- 提示: {warn}")
    for p in result["papers"]:
        meta = " · ".join(filter(None, [str(p["year"] or ""), p["venue"], ", ".join(p["sources"])]))
        lines.extend(["", f"## [{p['number']}] {p['title']}", "", meta, "", ", ".join(p["authors"]), "", p["url"]])
        if p.get("oa_pdf_url"):
            lines.extend(["", f"OA PDF: {p['oa_pdf_url']}"])
        lines.extend(["", p["abstract"]])
    return "\n".join(lines)
