"""Independent Peer-Review Consistency Auditor & Live BibTeX Hallucination Checker for Paper Studio 2.0."""
from __future__ import annotations

import asyncio
import difflib
import json
import math
import os
import re
from pathlib import Path
from typing import Any
from urllib.parse import quote

import httpx

from ..config import load_config, resolve_model_profile
from .llm_client import complete_chat
from .privacy import is_local_url

_TEX_CMD_ARG_RE = re.compile(r"\\(?:includegraphics|width|height|vspace|hspace|setlength|documentclass|usepackage|geometry|label|ref|autoref|cref|Cref|cite[a-z]*|bibliography|bibliographystyle)\*?(?:\[[^\]]*\])?\{[^}]*\}")
_TEX_MATH_NUM_RE = re.compile(
    r"(?<![A-Za-z0-9_\\])(\d+\.\d+\s*\\?%|\d+\s*\\?%|\d+\.\d+)(?![A-Za-z0-9_])"
)
_PVAL_RE = re.compile(r"\bp\s*([=<>≤≥])\s*(-?\d+(?:\.\d+)?(?:e-?\d+)?)", re.I)
_R2_RE = re.compile(r"\bR(?:\^2|\^\{2\}|²)\s*=\s*(-?\d+(?:\.\d+)?)", re.I)
_PCT_BOUND_RE = re.compile(
    r"\b(?:accuracy|precision|recall|f1|auc|auroc|sensitivity|specificity|准确率|精确率|召回率)\s*(?:of|is|was|reached|reaches|achieved|achieves|=|:|为|达)?\s*(\d+(?:\.\d+)?)\s*\\?%",
    re.I,
)


_TEX_DIM_RE = re.compile(r"(?<![A-Za-z0-9_])\d+(?:\.\d+)?\s*(?:pt|mm|cm|in|em|ex|px|bp|sp|pc)\b", re.I)
_VERSION_TOKEN_RE = re.compile(
    r"\b(?:v|ver\.?|gpt|claude|llama|qwen|deepseek|gemini|resnet|bert|vit|python|cuda|torch|revtex|arxiv)[\s\-_]*\d+(?:\.\d+)*\b",
    re.I,
)


def _extract_surname(author_field: str) -> str:
    """Extract first author's family name cleanly from both 'First Last' and 'Last, First' BibTeX forms."""
    first = (author_field or "").split(" and ")[0].strip()
    if not first:
        return ""
    if "," in first:
        before_comma = first.split(",", 1)[0].strip()
        parts = re.findall(r"[A-Za-z\u4e00-\u9fff\-']+", before_comma)
        return parts[-1].lower() if parts else ""
    parts = re.findall(r"[A-Za-z\u4e00-\u9fff\-']+", first)
    return parts[-1].lower() if parts else ""


def _strip_tex_comments(tex: str) -> str:
    lines = []
    for line in (tex or "").splitlines():
        cleaned = re.sub(r"(?<!\\)%.*$", "", line)
        lines.append(cleaned)
    return "\n".join(lines)


def _extract_cite_keys(tex: str) -> list[str]:
    clean = _strip_tex_comments(tex)
    keys: list[str] = []
    for m in re.finditer(r"\\cite[a-z]*\*?(?:\[[^\]]*\])*\{([^}]+)\}", clean):
        for k in m.group(1).split(","):
            ks = k.strip()
            if ks and ks not in keys:
                keys.append(ks)
    return keys


def _extract_fig_labels_and_refs(tex: str) -> tuple[list[str], list[str], list[str]]:
    clean = _strip_tex_comments(tex)
    labels = list(dict.fromkeys(re.findall(r"\\label\{(fig:[^}]+)\}", clean)))
    refs = list(dict.fromkeys(re.findall(r"\\(?:ref|autoref|cref|Cref|eqref)\{(fig:[^}]+)\}", clean)))
    includes = list(dict.fromkeys(re.findall(r"\\includegraphics(?:\[[^\]]*\])?\{([^}]+)\}", clean)))
    return labels, refs, includes


def _normalize_numeric_tokens(val: float) -> set[str]:
    """Build acceptable rounded textual representations of a ground-truth number."""
    out: set[str] = set()
    if not math.isfinite(val):
        return out
    for v in (val, abs(val)):
        for nd in (0, 1, 2, 3, 4):
            s = f"{v:.{nd}f}"
            out.add(s)
            if "." in s:
                out.add(s.rstrip("0").rstrip("."))
        # Also allow percentage representation if value looks like a proportion in [0, 1.05]
        if 0.0 <= v <= 1.05:
            pv = v * 100.0
            for nd in (0, 1, 2):
                ps = f"{pv:.{nd}f}"
                out.add(ps)
                out.add(ps + "%")
                if "." in ps:
                    trimmed = ps.rstrip("0").rstrip(".")
                    out.add(trimmed)
                    out.add(trimmed + "%")
        # Also allow proportion representation if value looks like a percentage in (1, 100]
        if 1.0 < v <= 100.0:
            out.add(f"{v:.1f}%")
            out.add(f"{v:.2f}%")
            out.add(f"{v:.0f}%")
            prop = v / 100.0
            for nd in (2, 3, 4):
                out.add(f"{prop:.{nd}f}")
    return out


def _collect_ground_truth_numbers(paper: dict[str, Any], figures: list[dict[str, Any]]) -> tuple[set[str], set[float]]:
    tokens: set[str] = set()
    floats: set[float] = set()

    def _harvest_text(txt: str) -> None:
        for m in re.finditer(r"-?\d+(?:\.\d+)?%?", txt or ""):
            raw = m.group(0).strip()
            if not raw:
                continue
            tokens.add(raw)
            num_s = raw.rstrip("%")
            try:
                fv = float(num_s)
                floats.add(fv)
                tokens.update(_normalize_numeric_tokens(fv))
            except ValueError:
                pass

    _harvest_text(str(paper.get("abstract_notes") or ""))
    for fig in figures:
        _harvest_text(str(fig.get("caption") or ""))
        _harvest_text(str(fig.get("title") or ""))
        for finding in fig.get("key_findings") or []:
            _harvest_text(str(finding))
        for sf in fig.get("subfigures") or []:
            _harvest_text(f"{sf.get('title', '')} {sf.get('finding', '')}")
        va = fig.get("vision_analysis") or {}
        for item in va.get("quantitative_findings") or []:
            _harvest_text(str(item))
        for item in va.get("key_trends") or []:
            _harvest_text(str(item))
        _harvest_text(str(va.get("suggested_caption") or ""))

        ds = fig.get("data_summary") or {}
        for v in [*(ds.get("ground_truth_numbers") or []), *(ds.get("derived_numbers") or [])]:
            try:
                fv = float(v)
                floats.add(fv)
                tokens.update(_normalize_numeric_tokens(fv))
            except (TypeError, ValueError):
                pass
        for col in ds.get("columns") or []:
            for stat_k in ("min", "max", "mean", "std", "median", "n"):
                if col.get(stat_k) is not None:
                    try:
                        fv = float(col[stat_k])
                        floats.add(fv)
                        tokens.update(_normalize_numeric_tokens(fv))
                    except (TypeError, ValueError):
                        pass
    # Also trust verified quantitative metrics from active Project Knowledge Metabolism cards
    try:
        from .. import storage as _st

        pid = str(paper.get("project_id") or "default")
        for kc in _st.list_knowledge_cards(pid, card_type="verified_finding", status="active", limit=60):
            if kc.get("review_state") != "confirmed":
                continue
            _harvest_text(str(kc.get("summary") or ""))
            for mv in kc.get("metrics") or []:
                try:
                    fv = float(mv)
                    floats.add(fv)
                    tokens.update(_normalize_numeric_tokens(fv))
                except (TypeError, ValueError):
                    pass
    except Exception:
        pass
    return tokens, floats


def _number_matches_ground_truth(raw_tok: str, gt_tokens: set[str], gt_floats: set[float]) -> bool:
    clean = raw_tok.replace(" ", "").replace("\\%", "%")
    if clean in gt_tokens or clean.rstrip("%") in gt_tokens:
        return True
    try:
        val = float(clean.rstrip("%"))
    except ValueError:
        return True
    # Standard statistical alpha thresholds (0.05, 0.01, 0.001, 0.0001) and common constants
    if val in {0.0, 0.5, 1.0, 0.05, 0.01, 0.001, 0.0001, 95.0, 99.0}:
        return True
    # Relative tolerance check (1.5% or 0.015 absolute) for rounded reporting
    is_pct = clean.endswith("%")
    candidates = [val]
    if is_pct:
        candidates.append(val / 100.0)
    elif 0.0 <= val <= 1.0:
        candidates.append(val * 100.0)
    for cand in candidates:
        for gt in gt_floats:
            if abs(cand - gt) <= max(0.015, abs(gt) * 0.006):
                return True
    return False


def parse_bibtex_entries(bib_text: str) -> list[dict[str, Any]]:
    """Brace-balanced BibTeX parser returning key, type, raw block, and normalized fields."""
    text = (bib_text or "").strip()
    if not text:
        return []
    entries: list[dict[str, Any]] = []
    i = 0
    n = len(text)
    while i < n:
        at = text.find("@", i)
        if at == -1:
            break
        m = re.match(r"@([A-Za-z]+)\s*([{(])", text[at:])
        if not m:
            i = at + 1
            continue
        entry_type = m.group(1).lower()
        open_ch = m.group(2)
        close_ch = "}" if open_ch == "{" else ")"
        start_body = at + m.end()
        depth = 1
        j = start_body
        while j < n and depth > 0:
            ch = text[j]
            if ch == open_ch:
                depth += 1
            elif ch == close_ch:
                depth -= 1
            j += 1
        raw_block = text[at:j].strip()
        body = text[start_body : j - 1].strip()
        i = j
        if entry_type in {"comment", "preamble", "string"}:
            continue
        comma = body.find(",")
        if comma == -1:
            continue
        cite_key = body[:comma].strip()
        fields_str = body[comma + 1 :]
        fields: dict[str, str] = {}
        pos = 0
        flen = len(fields_str)
        while pos < flen:
            fm = re.search(r"([A-Za-z0-9_\-]+)\s*=\s*", fields_str[pos:])
            if not fm:
                break
            fname = fm.group(1).lower()
            vstart = pos + fm.end()
            if vstart >= flen:
                break
            ch = fields_str[vstart]
            if ch == "{":
                d = 1
                k = vstart + 1
                while k < flen and d > 0:
                    if fields_str[k] == "{":
                        d += 1
                    elif fields_str[k] == "}":
                        d -= 1
                    k += 1
                val = fields_str[vstart + 1 : k - 1]
                pos = k
            elif ch == '"':
                k = vstart + 1
                while k < flen:
                    if fields_str[k] == '"' and fields_str[k - 1] != "\\":
                        break
                    k += 1
                val = fields_str[vstart + 1 : k]
                pos = k + 1
            else:
                k = vstart
                while k < flen and fields_str[k] not in ",\r\n":
                    k += 1
                val = fields_str[vstart:k]
                pos = k + 1
            cleaned = re.sub(r"\s+", " ", val.replace("{", "").replace("}", "")).strip()
            fields[fname] = cleaned
        entries.append(
            {
                "key": cite_key,
                "entry_type": entry_type,
                "title": fields.get("title", ""),
                "author": fields.get("author", ""),
                "year": fields.get("year", ""),
                "doi": re.sub(r"^https?://(?:dx\.)?doi\.org/", "", fields.get("doi", "").strip(), flags=re.I),
                "venue": fields.get("journal") or fields.get("booktitle") or fields.get("publisher") or "",
                "eprint": fields.get("eprint", ""),
                "fields": fields,
                "raw": raw_block,
            }
        )
    return entries


def _title_similarity(a: str, b: str) -> float:
    na = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", (a or "").lower()).strip()
    nb = re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", (b or "").lower()).strip()
    if not na or not nb:
        return 0.0
    seq = difflib.SequenceMatcher(None, na, nb).ratio()
    ta, tb = set(na.split()), set(nb.split())
    jaccard = len(ta & tb) / max(1, len(ta | tb))
    return max(seq, jaccard)


def _format_fixed_bibtex(key: str, entry_type: str, meta: dict[str, Any]) -> str:
    authors = " and ".join(meta.get("authors") or []) or meta.get("author") or "Unknown"
    title = meta.get("title") or ""
    year = str(meta.get("year") or "")
    venue = meta.get("venue") or ""
    doi = meta.get("doi") or ""
    etype = entry_type or ("inproceedings" if "conference" in venue.lower() or "proceedings" in venue.lower() else "article")
    venue_field = "booktitle" if etype == "inproceedings" else "journal"
    lines = [
        f"@{etype}{{{key},",
        f"  title = {{{{{title}}}}},",
        f"  author = {{{authors}}},",
    ]
    if venue:
        lines.append(f"  {venue_field} = {{{venue}}},")
    if year:
        lines.append(f"  year = {{{year}}},")
    if doi:
        lines.append(f"  doi = {{{doi}}},")
    lines.append("}")
    return "\n".join(lines)


async def _lookup_crossref(
    client: httpx.AsyncClient, doi: str, title: str, year: str = "", author: str = ""
) -> dict[str, Any] | None:
    try:
        if doi:
            r = await client.get(f"https://api.crossref.org/works/{quote(doi, safe='')}")
            if r.status_code == 200:
                item = r.json().get("message") or {}
                if item:
                    parsed = _parse_crossref_item(item)
                    parsed["matched_by_doi"] = True
                    return parsed
        if title:
            r = await client.get(
                "https://api.crossref.org/works",
                params={"query.bibliographic": title[:220], "rows": 5},
            )
            if r.status_code == 200:
                items = (r.json().get("message") or {}).get("items") or []
                best: tuple[float, dict[str, Any]] | None = None
                for it in items:
                    parsed = _parse_crossref_item(it)
                    sim = _title_similarity(title, parsed.get("title", ""))
                    score = sim
                    if year and parsed.get("year") == year:
                        score += 0.12
                    if author and parsed.get("authors"):
                        first_last = _extract_surname(author)
                        if first_last and first_last in " ".join(parsed["authors"]).lower():
                            score += 0.12
                    if sim >= 0.72 and (best is None or score > best[0]):
                        parsed["matched_by_doi"] = False
                        best = (score, parsed)
                if best:
                    return best[1]
    except Exception:
        return None
    return None


def _parse_crossref_item(item: dict[str, Any]) -> dict[str, Any]:
    titles = item.get("title") or []
    title = titles[0] if isinstance(titles, list) and titles else str(titles or "")
    authors = []
    for a in (item.get("author") or [])[:12]:
        name = " ".join(x for x in (a.get("given"), a.get("family")) if x).strip()
        if name:
            authors.append(name)
    year = ""
    for dk in ("published-print", "published-online", "issued", "created"):
        parts = ((item.get(dk) or {}).get("date-parts") or [[]])[0]
        if parts:
            year = str(parts[0])
            break
    venues = item.get("container-title") or []
    venue = venues[0] if isinstance(venues, list) and venues else str(venues or "")
    retracted = False
    for upd in item.get("update-to") or []:
        if "retract" in str(upd.get("type") or "").lower():
            retracted = True
    if "retracted" in title.lower():
        retracted = True
    return {
        "source": "CrossRef",
        "title": title,
        "authors": authors,
        "year": year,
        "venue": venue,
        "doi": str(item.get("DOI") or ""),
        "retracted": retracted,
    }


async def _lookup_openalex(
    client: httpx.AsyncClient, doi: str, title: str, year: str = "", author: str = ""
) -> dict[str, Any] | None:
    try:
        if doi:
            r = await client.get(f"https://api.openalex.org/works/https://doi.org/{quote(doi, safe='')}")
            if r.status_code == 200:
                parsed = _parse_openalex_item(r.json())
                parsed["matched_by_doi"] = True
                return parsed
        if title:
            r = await client.get(
                "https://api.openalex.org/works",
                params={"search": title[:220], "per-page": 5},
            )
            if r.status_code == 200:
                results = r.json().get("results") or []
                best: tuple[float, dict[str, Any]] | None = None
                for it in results:
                    parsed = _parse_openalex_item(it)
                    sim = _title_similarity(title, parsed.get("title", ""))
                    score = sim
                    if year and parsed.get("year") == year:
                        score += 0.12
                    if author and parsed.get("authors"):
                        first_last = _extract_surname(author)
                        if first_last and first_last in " ".join(parsed["authors"]).lower():
                            score += 0.12
                    if sim >= 0.72 and (best is None or score > best[0]):
                        parsed["matched_by_doi"] = False
                        best = (score, parsed)
                if best:
                    return best[1]
    except Exception:
        return None
    return None


def _parse_openalex_item(item: dict[str, Any]) -> dict[str, Any]:
    authors = [
        str((a.get("author") or {}).get("display_name") or "").strip()
        for a in (item.get("authorships") or [])[:12]
        if (a.get("author") or {}).get("display_name")
    ]
    venue = str((((item.get("primary_location") or {}).get("source") or {}).get("display_name")) or "")
    raw_doi = str(item.get("doi") or "")
    doi = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", raw_doi, flags=re.I)
    return {
        "source": "OpenAlex",
        "title": str(item.get("title") or item.get("display_name") or ""),
        "authors": authors,
        "year": str(item.get("publication_year") or ""),
        "venue": venue,
        "doi": doi,
        "retracted": bool(item.get("is_retracted")),
    }


def _build_audit_user_agent() -> str:
    mailto = os.environ.get("PROBELAB_CROSSREF_MAILTO", "").strip()
    if mailto and "@" in mailto and not mailto.lower().endswith(".local"):
        return f"ProbeLab/1.1 (+https://github.com/Kyriejian/ProbeLab; mailto:{mailto})"
    return "ProbeLab/1.1 (+https://github.com/Kyriejian/ProbeLab)"


async def verify_bibtex_entries(
    bib_text: str,
    manuscript_tex: str = "",
    *,
    lookup_fn: Any = None,
) -> dict[str, Any]:
    """Verify every BibTeX entry against CrossRef + OpenAlex and audit \\cite{} coverage."""
    entries = parse_bibtex_entries(bib_text)
    cited_keys = _extract_cite_keys(manuscript_tex)
    bib_keys = {e["key"] for e in entries}
    missing_in_bib = [k for k in cited_keys if k not in bib_keys]
    unused_in_tex = [e["key"] for e in entries if e["key"] not in set(cited_keys)] if cited_keys else []

    results: list[dict[str, Any]] = []

    async def _verify_one(entry: dict[str, Any], client: httpx.AsyncClient) -> dict[str, Any]:
        doi = entry["doi"]
        title = entry["title"]
        matched: dict[str, Any] | None = None
        if lookup_fn is not None:
            matched = await lookup_fn(doi, title)
        else:
            cr = await _lookup_crossref(client, doi, title, entry["year"], entry["author"])
            oa = await _lookup_openalex(client, doi, title, entry["year"], entry["author"])
            if cr and oa:
                # Always prefer exact DOI match (e.g., DataCite / arXiv DOIs resolved by OpenAlex) over title-only search!
                if oa.get("matched_by_doi") and not cr.get("matched_by_doi"):
                    matched = oa
                elif cr.get("matched_by_doi") and not oa.get("matched_by_doi"):
                    matched = cr
                else:
                    matched = {
                        **cr,
                        "retracted": bool(cr.get("retracted") or oa.get("retracted")),
                        "source": "CrossRef + OpenAlex",
                        "venue": cr.get("venue") or oa.get("venue") or "",
                    }
            else:
                matched = cr or oa

        if not matched:
            return {
                "key": entry["key"],
                "status": "fabricated",
                "title": title,
                "year": entry["year"],
                "doi": doi,
                "source": "CrossRef / OpenAlex",
                "similarity": 0.0,
                "issues": ["在 CrossRef 与 OpenAlex 中均未检索到匹配文献，疑似大模型虚构参考文献或 DOI/题名错误。"],
                "matched": None,
                "fixed_bibtex": "",
            }

        issues: list[str] = []
        sim = _title_similarity(title, matched.get("title", "")) if title else 1.0
        if matched.get("retracted"):
            issues.append("该文献已被官方标记为撤稿（Retracted），请立即核查并移除引用！")
        if title and sim < 0.85:
            issues.append(f"题名存在差异（相似度 {sim:.0%}）：官方题名为「{matched.get('title')}」。")
        if entry["year"] and matched.get("year") and str(entry["year"]).strip() != str(matched["year"]).strip():
            issues.append(f"年份不一致：BibTeX 写为 {entry['year']}，官方记录为 {matched['year']}。")
        if doi and matched.get("doi") and doi.lower() != str(matched["doi"]).lower():
            issues.append(f"DOI 不一致：BibTeX 为 {doi}，官方为 {matched['doi']}。")
        if entry["author"] and matched.get("authors"):
            first_bib_last = _extract_surname(entry["author"])
            matched_author_blob = " ".join(matched["authors"]).lower()
            if first_bib_last and len(first_bib_last) >= 2 and first_bib_last not in matched_author_blob:
                issues.append(f"第一作者姓氏「{first_bib_last}」未出现在官方作者列表（{', '.join(matched['authors'][:3])}）中。")

        if matched.get("retracted"):
            status = "retracted"
        elif issues:
            status = "mismatch"
        else:
            status = "verified"

        return {
            "key": entry["key"],
            "status": status,
            "title": title or matched.get("title", ""),
            "year": entry["year"] or matched.get("year", ""),
            "doi": doi or matched.get("doi", ""),
            "source": matched.get("source", "CrossRef"),
            "similarity": round(sim, 3),
            "issues": issues,
            "matched": matched,
            "fixed_bibtex": _format_fixed_bibtex(entry["key"], entry["entry_type"], matched) if status in {"mismatch", "verified"} else "",
        }

    headers = {"User-Agent": _build_audit_user_agent()}
    async with httpx.AsyncClient(timeout=14.0, headers=headers, follow_redirects=True) as client:
        sem = asyncio.Semaphore(5)

        async def _guarded(e: dict[str, Any]) -> dict[str, Any]:
            async with sem:
                return await _verify_one(e, client)

        if entries:
            results = await asyncio.gather(*(_guarded(e) for e in entries))

    counts = {
        "total": len(results),
        "verified": sum(1 for r in results if r["status"] == "verified"),
        "mismatch": sum(1 for r in results if r["status"] == "mismatch"),
        "retracted": sum(1 for r in results if r["status"] == "retracted"),
        "fabricated": sum(1 for r in results if r["status"] == "fabricated"),
    }
    return {
        "counts": counts,
        "entries": results,
        "cited_keys": cited_keys,
        "missing_in_bib": missing_in_bib,
        "unused_in_tex": unused_in_tex,
    }


def _run_deterministic_audit(
    paper: dict[str, Any],
    figures: list[dict[str, Any]],
    venue: dict[str, Any] | None,
) -> dict[str, Any]:
    tex = str(paper.get("manuscript_tex") or "")
    bib = str(paper.get("references_bib") or "")
    cwd = Path(paper["cwd"]) if paper.get("cwd") else None

    labels_in_tex, refs_in_tex, includes_in_tex = _extract_fig_labels_and_refs(tex)
    fig_labels_db = [str(f["label"]) for f in figures]
    all_valid_labels = set(labels_in_tex) | set(fig_labels_db)

    dangling_fig_refs = [r for r in refs_in_tex if r not in all_valid_labels]
    unreferenced_figs = [lbl for lbl in fig_labels_db if lbl not in set(refs_in_tex)]
    unplaced_figs = [lbl for lbl in fig_labels_db if lbl not in set(labels_in_tex)]

    missing_include_files: list[str] = []
    if cwd:
        for inc in includes_in_tex:
            cand = cwd / inc
            if not cand.is_file():
                # Allow omitted extension (.png/.pdf/.jpg/.svg)
                if not any((cwd / f"{inc}{ext}").is_file() for ext in (".png", ".pdf", ".jpg", ".jpeg", ".svg", ".eps")):
                    missing_include_files.append(inc)

    # Check figure DPI / resolution / two-column layout compliance
    layout_issues: list[dict[str, Any]] = []
    two_col = bool(paper.get("two_column"))
    for fig in figures:
        ord_i = fig.get("order_index", 1)
        fkind = str(fig.get("file_kind") or "").lower()
        w_px = int(fig.get("width_px") or 0)
        dpi = int(fig.get("dpi") or 0)
        if fkind in {"png", "jpg", "jpeg", "webp", "tiff", "tif"}:
            if w_px and w_px < 800:
                layout_issues.append(
                    {
                        "severity": "warning",
                        "code": "LOW_RESOLUTION",
                        "figure": f"Fig. {ord_i} ({fig['label']})",
                        "message": f"位图横向分辨率仅 {w_px}px（建议顶刊 >= 1200px 或导出 SVG/PDF 矢量图）。",
                    }
                )
            elif dpi and dpi < 250:
                layout_issues.append(
                    {
                        "severity": "info",
                        "code": "LOW_DPI",
                        "figure": f"Fig. {ord_i} ({fig['label']})",
                        "message": f"图像元数据 DPI 为 {dpi}（顶刊通常要求 >= 300 DPI）。",
                    }
                )
        sub_count = len(fig.get("subfigures") or [])
        if two_col and sub_count >= 3 and fig.get("layout_span") == "single":
            layout_issues.append(
                {
                    "severity": "info",
                    "code": "DOUBLE_COLUMN_SPAN",
                    "figure": f"Fig. {ord_i} ({fig['label']})",
                    "message": f"该图包含 {sub_count} 个子图面板，当前为双栏期刊模板，建议改为跨栏 \\begin{{figure*}} 排版以避免文字过小。",
                }
            )
        if not str(fig.get("caption") or "").strip():
            layout_issues.append(
                {
                    "severity": "warning",
                    "code": "MISSING_CAPTION",
                    "figure": f"Fig. {ord_i} ({fig['label']})",
                    "message": "该图件尚未填写图注（Caption），可能影响审稿人独立读图。",
                }
            )

    # Check mandatory venue sections
    missing_sections: list[str] = []
    tex_lower = tex.lower()
    if "\\begin{abstract}" not in tex_lower:
        missing_sections.append("Abstract")
    venue_notes = str((venue or {}).get("notes") or "").lower()
    if "limitation" in venue_notes and "limitation" not in tex_lower:
        missing_sections.append("Limitations")
    if "ethic" in venue_notes and "ethic" not in tex_lower:
        missing_sections.append("Ethics")
    if "impact" in venue_notes and "impact" not in tex_lower:
        missing_sections.append("Broader Impact / Impact Statement")

    # Dangling \cite{} keys
    bib_entries = parse_bibtex_entries(bib)
    bib_keys = {e["key"] for e in bib_entries}
    cited_keys = _extract_cite_keys(tex)
    dangling_cites = [k for k in cited_keys if k not in bib_keys]

    # Numerical Grounding Audit (intercept numbers in prose not backed by figures or CSVs)
    gt_tokens, gt_floats = _collect_ground_truth_numbers(paper, figures)
    ungrounded_numbers: list[dict[str, Any]] = []
    stat_sanity_issues: list[dict[str, Any]] = []

    in_doc = "\\begin{document}" not in tex
    in_fig_env = False
    for line_no, raw_line in enumerate(tex.splitlines(), 1):
        stripped = re.sub(r"(?<!\\)%.*$", "", raw_line).strip()
        if not stripped:
            continue
        if "\\begin{document}" in stripped:
            in_doc = True
            continue
        if "\\end{document}" in stripped:
            break
        if not in_doc:
            continue
        if re.search(r"\\begin\{figure\*?\}", stripped):
            in_fig_env = True
        if re.search(r"\\end\{figure\*?\}", stripped):
            in_fig_env = False
            continue
        if stripped.startswith(("\\section", "\\subsection", "\\title", "\\author", "\\bibliographystyle", "\\bibliography", "\\maketitle")):
            continue

        # Statistical sanity checks (always run)
        for pm in _PVAL_RE.finditer(stripped):
            try:
                pv = float(pm.group(2))
                if pv < 0 or pv > 1.0:
                    stat_sanity_issues.append(
                        {
                            "severity": "critical",
                            "code": "IMPOSSIBLE_P_VALUE",
                            "line": line_no,
                            "value": pm.group(0),
                            "excerpt": stripped[:180],
                            "message": f"统计 p 值越界（{pm.group(0)}），p 值必须位于 [0, 1] 区间内。",
                        }
                    )
            except ValueError:
                pass
        for r2m in _R2_RE.finditer(stripped):
            try:
                rv = float(r2m.group(1))
                if rv > 1.0:
                    stat_sanity_issues.append(
                        {
                            "severity": "critical",
                            "code": "IMPOSSIBLE_R2",
                            "line": line_no,
                            "value": r2m.group(0),
                            "excerpt": stripped[:180],
                            "message": f"决定系数 {r2m.group(0)} 大于 1.0，数学上不可能。",
                        }
                    )
            except ValueError:
                pass
        for pctm in _PCT_BOUND_RE.finditer(stripped):
            try:
                pctv = float(pctm.group(1))
                if pctv > 100.0:
                    stat_sanity_issues.append(
                        {
                            "severity": "critical",
                            "code": "IMPOSSIBLE_PERCENTAGE",
                            "line": line_no,
                            "value": pctm.group(0),
                            "excerpt": stripped[:180],
                            "message": f"指标百分比超过 100%（{pctm.group(0)}），请立即核验！",
                        }
                    )
            except ValueError:
                pass

        # Only audit prose lines outside figure layout commands for ungrounded numbers when ground truth exists
        if in_fig_env:
            continue
        prose_only = _TEX_CMD_ARG_RE.sub(" ", stripped)
        prose_only = re.sub(r"\\[A-Za-z]+\*?(?:\[[^\]]*\])?", " ", prose_only)
        prose_only = _TEX_DIM_RE.sub(" ", prose_only)
        prose_only = _VERSION_TOKEN_RE.sub(" ", prose_only)
        for nm in _TEX_MATH_NUM_RE.finditer(prose_only):
            tok = nm.group(1).strip()
            if not tok:
                continue
            # Skip years like 2024, 2025
            if re.fullmatch(r"(?:19|20)\d{2}", tok):
                continue
            if not _number_matches_ground_truth(tok, gt_tokens, gt_floats):
                ungrounded_numbers.append(
                    {
                        "line": line_no,
                        "value": tok,
                        "excerpt": stripped[:180],
                        "reason": "未在任何已上传 CSV 原始表格、图件定量结论或视觉读图结果中找到对应支撑数值。",
                    }
                )
                if len(ungrounded_numbers) >= 30:
                    break

    # Compute deterministic readiness score (0..100)
    score = 100
    score -= min(30, len(dangling_fig_refs) * 12)
    score -= min(20, len(missing_include_files) * 10)
    score -= min(25, len(stat_sanity_issues) * 15)
    score -= min(25, len(ungrounded_numbers) * 5)
    score -= min(18, len(dangling_cites) * 6)
    score -= min(15, len(unreferenced_figs) * 5)
    score -= min(10, len(missing_sections) * 4)
    score = max(15, score)

    return {
        "readiness_score": score,
        "ground_truth_count": len(gt_floats),
        "dangling_fig_refs": dangling_fig_refs,
        "unreferenced_figs": unreferenced_figs,
        "unplaced_figs": unplaced_figs,
        "missing_include_files": missing_include_files,
        "dangling_cites": dangling_cites,
        "missing_sections": missing_sections,
        "layout_issues": layout_issues,
        "ungrounded_numbers": ungrounded_numbers,
        "stat_sanity_issues": stat_sanity_issues,
    }


async def run_independent_paper_review(
    paper: dict[str, Any],
    figures: list[dict[str, Any]],
    venue: dict[str, Any] | None,
    *,
    reviewer_model_id: str = "",
) -> dict[str, Any]:
    """Run deterministic figure/numerical audit + optional independent Reviewer Agent LLM critique."""
    det = _run_deterministic_audit(paper, figures, venue)
    cfg = load_config()
    pair = resolve_model_profile(cfg, reviewer_model_id) if reviewer_model_id and reviewer_model_id != "primary" else None
    chat_cfg = pair[0] if pair else cfg.chat
    reviewer_label = pair[1] if pair else (chat_cfg.model or "Rule-Based Auditor")

    llm_review: dict[str, Any] = {
        "mode": "deterministic_only",
        "reviewer_model": reviewer_label,
        "verdict": "Major Revision" if det["readiness_score"] < 70 else ("Minor Revision" if det["readiness_score"] < 90 else "Ready for Submission"),
        "scores": {},
        "summary": "",
        "major_issues": [],
        "minor_issues": [],
        "revision_checklist": [],
        "privacy_report": {},
    }

    if chat_cfg.api_key.strip() or is_local_url(chat_cfg.base_url):
        fig_brief = []
        for f in figures:
            ds = f.get("data_summary") or {}
            cols_summary = ", ".join(
                f"{c['name']}(min={c.get('min')},mean={c.get('mean')},max={c.get('max')})"
                for c in (ds.get("columns") or [])[:6]
            )
            fig_brief.append(
                f"- Fig. {f['order_index']} (`{f['label']}`): {f.get('title') or f['file_path']} | "
                f"Caption: {f.get('caption') or '无'} | Key findings: {'; '.join(f.get('key_findings') or []) or '无'} | "
                f"CSV: {cols_summary or '未绑定'}"
            )
        prompt = (
            f"你是一位严谨的顶会/顶刊独立审稿人（目标会场：{(venue or {}).get('short_name', 'Top Venue')}）。\n"
            "请以严格、客观的同行评审标准审查下方 LaTeX 手稿，并结合已验证的图件/CSV 原始数据与程序化核验结果，"
            "严格返回一个 JSON 对象（不要用 Markdown 代码块以外的多余文字）：\n"
            "{\n"
            '  "verdict": "Strong Accept | Weak Accept | Borderline | Minor Revision | Major Revision",\n'
            '  "scores": {"originality": 1-10, "soundness": 1-10, "rigor": 1-10, "clarity": 1-10, "reproducibility": 1-10},\n'
            '  "summary": "2-4 句整体审稿意见",\n'
            '  "major_issues": ["严重问题 1（含具体章节/数据/图表引用）"],\n'
            '  "minor_issues": ["次要修改建议 1"],\n'
            '  "revision_checklist": ["可直接执行的修订清单条目 1"]\n'
            "}\n\n"
            f"【已上传科研图件与原始数据真相】\n{chr(10).join(fig_brief) or '（尚未上传图件）'}\n\n"
            f"【程序化核验摘要】\n"
            f"- 悬空图引用: {det['dangling_fig_refs']}\n"
            f"- 未在正文讨论的图件: {det['unreferenced_figs']}\n"
            f"- 无依据数值预警 ({len(det['ungrounded_numbers'])} 处): {[x['value'] for x in det['ungrounded_numbers'][:10]]}\n"
            f"- 统计合理性错误: {[x['message'] for x in det['stat_sanity_issues']]}\n"
            f"- 悬空引文键: {det['dangling_cites']}\n"
            f"- 缺失必要章节: {det['missing_sections']}\n\n"
            f"【LaTeX 手稿全文（截断至 14000 字符）】\n{str(paper.get('manuscript_tex') or '')[:14000]}"
        )
        try:
            resp = await complete_chat(
                cfg=chat_cfg,
                messages=[
                    {"role": "system", "content": "You are an independent, rigorous scientific peer reviewer. Output strictly valid JSON."},
                    {"role": "user", "content": prompt},
                ],
                tools=None,
                stream=False,
                max_tokens=2200,
            )
            raw_json = re.sub(r"^```(?:json)?\s*|\s*```$", "", resp.text.strip(), flags=re.I)
            m_obj = re.search(r"\{[\s\S]*\}", raw_json)
            parsed = json.loads(m_obj.group(0) if m_obj else raw_json)
            if isinstance(parsed, dict):
                llm_review.update(
                    {
                        "mode": "hybrid_llm_and_deterministic",
                        "verdict": str(parsed.get("verdict") or llm_review["verdict"]),
                        "scores": parsed.get("scores") if isinstance(parsed.get("scores"), dict) else {},
                        "summary": str(parsed.get("summary") or ""),
                        "major_issues": [str(x) for x in (parsed.get("major_issues") or [])][:10],
                        "minor_issues": [str(x) for x in (parsed.get("minor_issues") or [])][:10],
                        "revision_checklist": [str(x) for x in (parsed.get("revision_checklist") or [])][:12],
                        "privacy_report": resp.privacy_report,
                    }
                )
        except Exception as exc:
            llm_review["summary"] = f"已完成本地程序化核验；独立审稿大模型未执行（{exc}）。"
    else:
        llm_review["summary"] = (
            "已完成本地零幻觉程序化核验（图件交叉引用、分辨率/双栏规范、无依据数值拦截、统计合理性与引文完整性）。"
            "在「设置 → 对话大模型 / 多模型池」配置密钥或本地 Ollama 后可进一步触发独立审稿人深度评审。"
        )
        if det["ungrounded_numbers"]:
            llm_review["major_issues"].append(
                f"拦截到 {len(det['ungrounded_numbers'])} 处未在原始表格或图件结论中出现的正文数值（如 {', '.join(x['value'] for x in det['ungrounded_numbers'][:5])}），请补充原始 CSV 或核对计算。"
            )
        if det["dangling_fig_refs"]:
            llm_review["major_issues"].append(f"存在未定义的图引用：{', '.join(det['dangling_fig_refs'])}。")
        if det["stat_sanity_issues"]:
            llm_review["major_issues"].extend(x["message"] for x in det["stat_sanity_issues"])
        if det["dangling_cites"]:
            llm_review["minor_issues"].append(f"正文引用了 references.bib 中缺失的条目：{', '.join(det['dangling_cites'])}。")
        if det["unreferenced_figs"]:
            llm_review["minor_issues"].append(f"以下图件尚未在正文中通过 \\ref 讨论：{', '.join(det['unreferenced_figs'])}。")

    return {
        "deterministic": det,
        "peer_review": llm_review,
    }
