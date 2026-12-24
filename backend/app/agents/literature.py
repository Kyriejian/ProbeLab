"""Federated, provenance-preserving bibliographic search."""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import re
from typing import Any
from urllib.parse import quote, unquote

import httpx

SOURCES = {"OpenAlex": "openalex", "arXiv": "arxiv", "PubMed": "pubmed", "Crossref": "crossref"}


def _text(value: Any) -> str:
    return " ".join(str(value or "").split())


def _doi(raw: str) -> str:
    value = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", _text(raw), flags=re.I)
    return unquote(value).lower() if re.fullmatch(r"10\.\d{4,9}/\S+", value) else ""


def crossref_fields(row: dict) -> dict:
    def updates(key):
        items=[]
        for notice in row.get(key) or []:
            if not isinstance(notice,dict):
                continue
            doi=_doi(notice.get("DOI") or notice.get("doi"))
            kind=_text(notice.get("type")).casefold()
            if kind in {"correction","erratum","corrigendum","retraction","withdrawal","expression_of_concern",
                        "expression-of-concern","partial_retraction","partial-retraction","removal","addendum","update"}:
                items.append({"type":kind,"doi":doi})
        return items
    return {"volume": row.get("volume"), "issue": row.get("issue"), "pages": row.get("page"),
            "updated_by":updates("updated-by"),"update_to":updates("update-to"),
            "type": row.get("type"), "abstract_available": bool(row.get("abstract")),
            "abstract": _text(re.sub(r"<[^>]+>", " ", row.get("abstract") or ""))[:1000]}


async def crossref(query: str, limit: int, year: int | None) -> list[dict]:
    params = {"query.bibliographic": query, "rows": limit}
    if year:
        params["filter"] = f"from-pub-date:{year}-01-01"
    async with httpx.AsyncClient(timeout=16) as client:
        res = await client.get("https://api.crossref.org/works", params=params)
        res.raise_for_status()
        rows = res.json()["message"]["items"]
    return [
        {
            "title": (r.get("title") or [""])[0], "doi": r.get("DOI"),
            "year": ((r.get("published") or {}).get("date-parts") or [[None]])[0][0],
            "authors": [_text(f"{a.get('given','')} {a.get('family') or a.get('name','')}") for a in r.get("author", [])[:10]],
            "venue": (r.get("container-title") or [""])[0],
            **crossref_fields(r),
            "cited_by_count": r.get("is-referenced-by-count"),
        }
        for r in rows
    ]


def normalize(raw: dict, source: str) -> dict:
    year = re.search(r"\b(?:19|20)\d{2}\b", _text(raw.get("year") or raw.get("published") or raw.get("pubdate")))
    doi = _doi(raw.get("doi"))
    link = _text(raw.get("url"))
    if doi:
        link = "https://doi.org/" + quote(doi, safe="/")
    if not re.fullmatch(r"https?://[^\s<>\"']+", link):
        link = ""
    return {
        "title": _text(raw.get("title")), "year": int(year[0]) if year else None,
        "authors": [_text(a) for a in raw.get("authors") or [] if a],
        "doi": doi, "url": link, "venue": _text(raw.get("venue") or raw.get("journal")),
        "abstract": _text(raw.get("abstract"))[:1200], "sources": [source],
        "citations": raw.get("cited_by_count", raw.get("is_referenced_by_count")),
        "retracted":raw.get("retracted") is True,
        **{k:raw.get(k) for k in ("volume","issue","pages","type","abstract_available","updated_by","update_to")},
    }


def merge_papers(rows: list[dict]) -> list[dict]:
    unique = []
    for paper in rows:
        name = re.sub(r"[\W_]+", "", paper["title"].casefold())
        if not name:
            continue
        for old in unique:
            if old["doi"] and paper["doi"]:
                if old["doi"] != paper["doi"]:
                    continue
            elif (name != re.sub(r"[\W_]+", "", old["title"].casefold())
                  or (old["year"] and paper["year"] and old["year"] != paper["year"])):
                continue
            if paper["doi"] and not old["doi"]:
                old["url"] = paper["url"]
            old["retracted"] = bool(old.get("retracted") or paper.get("retracted"))
            for key in paper:
                if old[key] in (None, "", []):
                    old[key] = paper[key]
            old["sources"] = list(dict.fromkeys(old["sources"] + paper["sources"]))
            break
        else:
            unique.append(paper)
    return unique


def evidence_excerpt(result: dict) -> str:
    """Keep list position distinct from bibliographic issue numbers."""
    papers = result.get("papers") or []
    lines = [f"检索 {result.get('query','')[:100]} · {result.get('retrieved','')} · {len(papers)} 项，序号仅指检索位置。"]
    for idx, paper in enumerate(papers,1):
        authors = paper.get("authors") or []
        lines.append(f"序号{idx} | {paper.get('title','')[:105]} | {paper.get('doi') or paper.get('url','')[:80]} | "
                     f"{authors[0] if authors else '—'} | {paper.get('year')} | {paper.get('venue','')[:55]} | "
                     f"卷{paper.get('volume')} 期{paper.get('issue')} 页{paper.get('pages')} | "
                     f"{','.join(paper.get('sources',[]))} 被引{paper.get('citations')}")
    return "\n".join(lines)


async def search(executor, args: dict) -> dict:
    query = _text(args.get("query"))
    if not 1 <= len(query) <= 400:
        raise ValueError("请输入 1–400 字的文献关键词或 DOI。")
    limit = max(1, min(20, int(args.get("limit") or 8)))
    since = int(args.get("from_year") or 0) or None
    sources = list(dict.fromkeys(args.get("sources") or SOURCES))
    if any(name not in SOURCES for name in sources):
        raise ValueError("未知文献来源")
    doi = _doi(query)
    if doi:
        if "Crossref" not in sources:
            raise ValueError("直接查询 DOI 需要选择 Crossref。")
        sources = ["Crossref"]
        since = None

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
            batch = await asyncio.wait_for(fetch(name), timeout=22)
            papers = [normalize(r, name) for r in batch]
            return [p for p in papers if not since or (p["year"] or 0) >= since], None
        except httpx.HTTPStatusError as exc:
            return [], f"HTTP {exc.response.status_code}"
        except (asyncio.TimeoutError, httpx.TimeoutException):
            return [], "请求超时"
        except Exception as exc:
            return [], type(exc).__name__

    batches = await asyncio.gather(*(collect(name) for name in sources))
    counts, errors, papers = {}, {}, []
    for source, (items, error) in zip(sources, batches):
        if error:
            errors[source] = error
        else:
            counts[source] = len(items)
            papers.extend(items)
    records = merge_papers(papers)
    for i, record in enumerate(records, 1):
        record["number"] = i
    return {"query": query, "from_year": since, "retrieved": dt.datetime.now(dt.timezone.utc).isoformat(),
            "counts": counts, "errors": errors, "papers": records}


def _escape_tex(value: str) -> str:
    return re.sub(r"[\\{}%$#&_~^]", lambda m: {
        "\\": r"\textbackslash{}", "~": r"\textasciitilde{}", "^": r"\textasciicircum{}"
    }.get(m[0], "\\" + m[0]), str(value))


def bibliography(papers: list[dict]) -> str:
    entries = []
    for p in papers:
        fields = {"title": p["title"], "author": " and ".join(p["authors"]),
                  "year": p["year"], "journal": p["venue"], "doi": p["doi"], "url": p["url"]}
        fields.update(volume=p.get("volume"), number=p.get("issue"), pages=p.get("pages"))
        lines = [f"  {k} = {{{_escape_tex(v)}}}" for k, v in fields.items() if v]
        kind = "article" if p.get("type") == "journal-article" and p["venue"] else "misc"
        entries.append(f"@{kind}{{ref{p['number']},\n" + ",\n".join(lines) + "\n}")
    return "\n\n".join(entries) + "\n"


def report(result: dict) -> str:
    lines = ["# 文献检索记录", "", result["query"], "", result["retrieved"], "",
             "以下为数据库题录，未核验全文。不同来源可能只提供前几位作者，投稿前请复核。", ""]
    for source, err in result["errors"].items():
        lines.append(f"- {source} 未完成 ({err})")
    for p in result["papers"]:
        lines.extend(["", f"## [{p['number']}] {p['title']}", "",
                      " · ".join(filter(None, [str(p["year"] or ""), p["venue"], ", ".join(p["sources"])])),
                      "", ", ".join(p["authors"]), "", p["url"], "", p["abstract"]])
    return "\n".join(lines)
