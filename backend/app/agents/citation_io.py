"""Lossless bibliographic citation I/O: unified BibTeX, RIS, and DOI/arXiv normalizer.

All BibTeX parsing/generation across the codebase delegates here to avoid duplicate parsers.
Imports perform concurrency-safe atomic deduplication via ``app.db.pdf_citations_jobs``.
"""
from __future__ import annotations

import re
import unicodedata
from typing import Any

from ..db import pdf_citations_jobs

_BIBTEX_ENTRY_TYPES = {
    "article",
    "inproceedings",
    "conference",
    "proceedings",
    "book",
    "incollection",
    "inbook",
    "phdthesis",
    "mastersthesis",
    "techreport",
    "unpublished",
    "misc",
    "booklet",
    "manual",
}

_BOOKTITLE_TYPES = {"inproceedings", "conference", "incollection", "inbook", "proceedings"}

_RIS_TO_BIBTEX_TYPE: dict[str, str] = {
    "JOUR": "article",
    "JFULL": "article",
    "EJOUR": "article",
    "MGZN": "article",
    "NEWS": "article",
    "CONF": "inproceedings",
    "CPAPER": "inproceedings",
    "BOOK": "book",
    "EBOOK": "book",
    "EDBOOK": "book",
    "CHAP": "incollection",
    "ECHAP": "incollection",
    "THES": "phdthesis",
    "RPRT": "techreport",
    "UNPB": "unpublished",
    "GEN": "misc",
    "ELEC": "misc",
    "DATA": "misc",
    "COMP": "misc",
    "PREPRINT": "misc",
}

_BIBTEX_TO_RIS_TYPE: dict[str, str] = {
    "article": "JOUR",
    "inproceedings": "CONF",
    "conference": "CONF",
    "proceedings": "CONF",
    "book": "BOOK",
    "incollection": "CHAP",
    "inbook": "CHAP",
    "phdthesis": "THES",
    "mastersthesis": "THES",
    "techreport": "RPRT",
    "unpublished": "UNPB",
    "misc": "GEN",
    "booklet": "GEN",
    "manual": "GEN",
}

_RIS_TAG_RE = re.compile(r"^([A-Z0-9]{2})\s{1,2}-\s?(.*)$")
_CTRL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_DOI_EXTRACT_RE = re.compile(r"10\.\d{4,9}/[-._;()/:A-Za-z0-9]+")
_ARXIV_NEW_RE = re.compile(r"(?:arxiv\.org/(?:abs|pdf)/|arxiv:\s*)?(\d{4}\.\d{4,5}(?:v\d+)?)(?:\.pdf)?", re.I)
_ARXIV_OLD_RE = re.compile(r"(?:arxiv\.org/(?:abs|pdf)/|arxiv:\s*)?([a-z\-]+(?:\.[a-z\-]+)?/\d{7}(?:v\d+)?)(?:\.pdf)?", re.I)


def _clean_line_text(value: Any) -> str:
    if value is None:
        return ""
    raw = unicodedata.normalize("NFC", str(value))
    raw = _CTRL_CHARS_RE.sub(" ", raw)
    return " ".join(raw.split())


def _safe_bibtex_value(value: Any) -> str:
    """Clean control characters and ensure balanced braces for safe BibTeX field serialization."""
    text = _clean_line_text(value)
    if not text:
        return ""
    # Prevent stray '@' at start of internal tokens if formatted across lines, and fix unbalanced braces
    balance = 0
    out: list[str] = []
    for ch in text:
        if ch == "{":
            balance += 1
            out.append(ch)
        elif ch == "}":
            if balance > 0:
                balance -= 1
                out.append(ch)
            else:
                out.append(r"\}")
        else:
            out.append(ch)
    if balance > 0:
        # Close or escape unmatched opening braces from the right
        rebuilt: list[str] = []
        rem = balance
        for ch in reversed(out):
            if ch == "{" and rem > 0:
                rebuilt.append(r"\{")
                rem -= 1
            else:
                rebuilt.append(ch)
        return "".join(reversed(rebuilt))
    return "".join(out)


def _safe_bibtex_key(raw_key: str, fallback: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_.:/\-]+", "", str(raw_key or "").strip())
    return cleaned[:80] or fallback


def _safe_ris_value(value: Any) -> str:
    """Sanitize a RIS field value so embedded newlines cannot inject fake RIS tags (`ER  - `)."""
    text = _clean_line_text(value)
    # _clean_line_text collapses all whitespace (including \r and \n) to single spaces
    return text


def normalize_doi(raw: Any) -> str:
    """Normalize a DOI URL/URN/string into bare canonical DOI (or '' if not a valid DOI)."""
    text = _clean_line_text(raw)
    if not text:
        return ""
    text = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*|urn:doi:)", "", text, flags=re.I).strip()
    m = _DOI_EXTRACT_RE.search(text)
    if not m:
        return ""
    doi = m.group(0).rstrip(".,;)]\"'")
    return doi.lower()


def normalize_arxiv_id(raw: Any) -> str:
    """Extract canonical arXiv identifier (e.g. '2401.12345' or 'hep-th/9901001'), else ''."""
    text = _clean_line_text(raw)
    if not text:
        return ""
    m_new = _ARXIV_NEW_RE.fullmatch(text) or _ARXIV_NEW_RE.search(text)
    if m_new and ("arxiv" in text.lower() or re.fullmatch(r"\d{4}\.\d{4,5}(?:v\d+)?", text, flags=re.I)):
        return m_new.group(1).lower()
    m_old = _ARXIV_OLD_RE.fullmatch(text) or _ARXIV_OLD_RE.search(text)
    if m_old and ("arxiv" in text.lower() or re.fullmatch(r"[a-z\-]+(?:\.[a-z\-]+)?/\d{7}(?:v\d+)?", text, flags=re.I)):
        return m_old.group(1).lower()
    return ""


def strip_arxiv_version(arxiv_id: str) -> str:
    return re.sub(r"v\d+$", "", str(arxiv_id or "").strip(), flags=re.I).lower()


def normalize_citation_identifiers(items: str | list[str]) -> list[dict[str, Any]]:
    """Batch-normalize mixed DOIs and arXiv IDs from text lines or a list of identifiers."""
    if isinstance(items, str):
        tokens = [tok.strip() for tok in re.split(r"[\r\n,;]+", items) if tok.strip()]
    else:
        tokens = [_clean_line_text(x) for x in items if _clean_line_text(x)]
    out: list[dict[str, Any]] = []
    for raw in tokens:
        doi = normalize_doi(raw)
        if doi:
            out.append({"raw": raw, "kind": "doi", "normalized": doi, "warning": ""})
            continue
        aid = normalize_arxiv_id(raw)
        if aid:
            out.append({"raw": raw, "kind": "arxiv", "normalized": aid, "warning": ""})
            continue
        out.append({"raw": raw, "kind": "invalid", "normalized": "", "warning": f"无法识别为有效的 DOI 或 arXiv ID：{raw[:80]}"})
    return out


def _year_from_any(value: Any) -> int | None:
    m = re.search(r"\b(?:19|20)\d{2}\b", str(value or ""))
    return int(m.group(0)) if m else None


def _split_bibtex_authors(author_str: str) -> list[str]:
    raw = _clean_line_text(author_str)
    if not raw:
        return []
    return [_clean_line_text(part) for part in re.split(r"\s+and\s+", raw, flags=re.I) if _clean_line_text(part)]


def _strip_bibtex_braces(val: str) -> str:
    cleaned = val.replace(r"\{", "\x00LBRACE\x00").replace(r"\}", "\x00RBRACE\x00")
    cleaned = cleaned.replace("{", "").replace("}", "")
    cleaned = cleaned.replace("\x00LBRACE\x00", "{").replace("\x00RBRACE\x00", "}")
    return re.sub(r"\s+", " ", cleaned).strip()


def parse_bibtex_with_warnings(bib_text: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Brace/paren-balanced BibTeX parser returning normalized entries and explicit parse warnings."""
    text = (bib_text or "").lstrip("\ufeff").strip()
    if not text:
        return [], []

    entries: list[dict[str, Any]] = []
    warnings: list[str] = []
    strings: dict[str, str] = {}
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
        raw_type = m.group(1).lower()
        open_ch = m.group(2)
        close_ch = "}" if open_ch == "{" else ")"
        start_body = at + m.end()
        depth = 1
        j = start_body
        in_quotes = False
        while j < n and depth > 0:
            ch = text[j]
            if ch == '"' and text[j - 1] != "\\":
                in_quotes = not in_quotes
            elif not in_quotes:
                if ch == open_ch:
                    depth += 1
                elif ch == close_ch:
                    depth -= 1
            j += 1

        if depth != 0:
            warnings.append(f"BibTeX 条目 @{raw_type} 花括号/括号未闭合，已跳过尾部残缺内容。")
            break

        raw_block = text[at:j].strip()
        body = text[start_body : j - 1].strip()
        i = j

        if raw_type in {"comment", "preamble"}:
            continue
        if raw_type == "string":
            sm = re.match(r"([A-Za-z0-9_\-]+)\s*=\s*[\{\"](.*)[\}\"]\s*$", body, flags=re.S)
            if sm:
                strings[sm.group(1).lower()] = _strip_bibtex_braces(sm.group(2))
            continue

        comma = body.find(",")
        if comma == -1:
            warnings.append(f"BibTeX 条目 @{raw_type} 缺少 citekey 与逗号分隔，已跳过。")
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
            while vstart < flen and fields_str[vstart].isspace():
                vstart += 1
            if vstart >= flen:
                break
            ch = fields_str[vstart]
            if ch == "{":
                d = 1
                k = vstart + 1
                while k < flen and d > 0:
                    if fields_str[k] == "{" and fields_str[k - 1] != "\\":
                        d += 1
                    elif fields_str[k] == "}" and fields_str[k - 1] != "\\":
                        d -= 1
                    k += 1
                val = fields_str[vstart + 1 : k - 1] if d == 0 else fields_str[vstart + 1 : k]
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
                raw_bare = fields_str[vstart:k].strip()
                val = strings.get(raw_bare.lower(), raw_bare)
                pos = k + 1
            fields[fname] = _strip_bibtex_braces(val)

        entry_type = raw_type if raw_type in _BIBTEX_ENTRY_TYPES else "misc"
        if raw_type not in _BIBTEX_ENTRY_TYPES:
            warnings.append(f"条目 {cite_key or '(未命名)'} 类型 @{raw_type} 已规范映射为 @misc。")

        doi_norm = normalize_doi(fields.get("doi") or "")
        eprint = fields.get("eprint") or ""
        arxiv_norm = normalize_arxiv_id(eprint or fields.get("arxivid") or fields.get("url") or "")
        author_raw = fields.get("author", "")
        authors_list = _split_bibtex_authors(author_raw)
        year_raw = fields.get("year", "")
        journal = fields.get("journal", "")
        booktitle = fields.get("booktitle", "")
        venue = journal or booktitle or fields.get("publisher") or ""
        volume = fields.get("volume", "")
        issue = fields.get("number") or fields.get("issue") or ""
        pages = fields.get("pages", "").replace("--", "-")

        entries.append(
            {
                "key": cite_key,
                "entry_type": entry_type,
                "title": fields.get("title", ""),
                "author": author_raw,
                "authors": authors_list,
                "year": year_raw,
                "doi": doi_norm,
                "arxiv_id": arxiv_norm,
                "venue": venue,
                "journal": journal,
                "booktitle": booktitle,
                "volume": volume,
                "issue": issue,
                "pages": pages,
                "abstract": fields.get("abstract", ""),
                "url": fields.get("url", ""),
                "eprint": eprint,
                "fields": fields,
                "raw": raw_block,
            }
        )

    return entries, warnings


def parse_bibtex_entries(bib_text: str) -> list[dict[str, Any]]:
    """Backwards-compatible BibTeX parser returning normalized entry dicts."""
    entries, _ = parse_bibtex_with_warnings(bib_text)
    return entries


def format_fixed_bibtex(key: str, entry_type: str, meta: dict[str, Any]) -> str:
    """Format a verified BibTeX entry with double-braced title (Paper Studio / Audit format)."""
    authors = " and ".join(meta.get("authors") or []) or meta.get("author") or "Unknown"
    title = _safe_bibtex_value(meta.get("title") or "")
    year = _safe_bibtex_value(meta.get("year") or "")
    venue = _safe_bibtex_value(meta.get("venue") or meta.get("journal") or meta.get("booktitle") or "")
    doi = normalize_doi(meta.get("doi") or "") or _safe_bibtex_value(meta.get("doi") or "")
    etype = (entry_type or "").lower() or (
        "inproceedings" if ("conference" in venue.lower() or "proceedings" in venue.lower()) else "article"
    )
    if etype not in _BIBTEX_ENTRY_TYPES:
        etype = "misc"
    venue_field = "booktitle" if etype in _BOOKTITLE_TYPES else "journal"
    safe_key = _safe_bibtex_key(key, "ref")
    lines = [
        f"@{etype}{{{safe_key},",
        f"  title = {{{{{title}}}}},",
        f"  author = {{{_safe_bibtex_value(authors)}}},",
    ]
    if venue:
        lines.append(f"  {venue_field} = {{{venue}}},")
    if year:
        lines.append(f"  year = {{{year}}},")
    if doi:
        lines.append(f"  doi = {{{doi}}},")
    lines.append("}")
    return "\n".join(lines)


def _derive_cite_key(paper: dict[str, Any], used_keys: set[str]) -> str:
    raw_key = str(paper.get("bibtex_key") or "").strip()
    if raw_key:
        base = _safe_bibtex_key(raw_key, "Paper")
    else:
        authors = paper.get("authors") or []
        first_au = str(authors[0] if authors else "Paper").strip()
        surname_part = first_au.split(",")[0] if "," in first_au else (first_au.split()[-1] if first_au.split() else "Paper")
        first_author = re.sub(r"[^A-Za-z0-9]", "", surname_part) or "Paper"
        yr = str(paper.get("year") or "nd")
        pid_frag = re.sub(r"[^A-Za-z0-9]", "", str(paper.get("id") or ""))[:6] or "ref"
        base = f"{first_author}{yr}{pid_frag}"
    key = base
    suffix = 2
    while key in used_keys:
        key = f"{base}_{suffix}"
        suffix += 1
    used_keys.add(key)
    return key


def export_papers_to_bibtex(papers: list[dict[str, Any]]) -> str:
    """Export project papers to lossless, injection-safe BibTeX preserving entry_type & extended fields."""
    entries: list[str] = []
    used_keys: set[str] = set()
    for paper in papers:
        authors = paper.get("authors") or []
        author_text = " and ".join(_clean_line_text(a) for a in authors if _clean_line_text(a)) or "Unknown"
        key = _derive_cite_key(paper, used_keys)
        raw_etype = str(paper.get("entry_type") or "").strip().lower()
        etype = raw_etype if raw_etype in _BIBTEX_ENTRY_TYPES else "article"
        venue_text = _safe_bibtex_value(paper.get("journal") or paper.get("venue") or "")
        venue_field = "booktitle" if etype in _BOOKTITLE_TYPES else "journal"

        fields: list[tuple[str, Any]] = [
            ("title", paper.get("title")),
            ("author", author_text),
            ("year", paper.get("year")),
            (venue_field, venue_text),
            ("volume", paper.get("volume")),
            ("number", paper.get("issue")),
            ("pages", paper.get("pages")),
            ("doi", normalize_doi(paper.get("doi")) or paper.get("doi")),
            ("eprint", paper.get("arxiv_id")),
            ("abstract", paper.get("abstract")),
        ]
        body_lines = []
        for fname, fval in fields:
            if fval in (None, ""):
                continue
            safe_val = _safe_bibtex_value(fval)
            if safe_val:
                body_lines.append(f"  {fname} = {{{safe_val}}}")
        if paper.get("arxiv_id"):
            body_lines.append("  archivePrefix = {arXiv}")
        body = ",\n".join(body_lines)
        entries.append(f"@{etype}{{{key},\n{body}\n}}")
    return "\n\n".join(entries) + ("\n" if entries else "")


# ---------------------------------------------------------------------------
# RIS Parser & Generator (.ris TY .. ER)
# ---------------------------------------------------------------------------

def parse_ris_entries(ris_text: str) -> tuple[list[dict[str, Any]], list[str]]:
    """Parse RIS (TY .. ER) citation records into normalized paper dicts + explicit warnings."""
    text = (ris_text or "").lstrip("\ufeff")
    if not text.strip():
        return [], []

    records: list[dict[str, Any]] = []
    warnings: list[str] = []
    current: dict[str, list[str]] | None = None
    last_tag: str = ""
    orphan_lines = 0

    def _finalize(rec: dict[str, list[str]], idx_num: int) -> None:
        raw_ty = (rec.get("TY") or ["JOUR"])[0].strip().upper()
        entry_type = _RIS_TO_BIBTEX_TYPE.get(raw_ty, "misc")
        if raw_ty not in _RIS_TO_BIBTEX_TYPE:
            warnings.append(f"RIS 第 {idx_num} 条记录类型 TY={raw_ty} 已映射为 misc。")

        title = _clean_line_text(" ".join(rec.get("TI") or rec.get("T1") or []))
        authors = [_clean_line_text(a) for a in (rec.get("AU") or rec.get("A1") or []) if _clean_line_text(a)]
        year = None
        for y_cand in [*(rec.get("PY") or []), *(rec.get("Y1") or []), *(rec.get("DA") or [])]:
            year = _year_from_any(y_cand)
            if year:
                break
        journal = _clean_line_text(
            " ".join(rec.get("JO") or rec.get("JF") or rec.get("T2") or rec.get("JA") or rec.get("BT") or [])
        )
        volume = _clean_line_text(" ".join(rec.get("VL") or []))
        issue = _clean_line_text(" ".join(rec.get("IS") or []))
        sp = _clean_line_text(" ".join(rec.get("SP") or []))
        ep = _clean_line_text(" ".join(rec.get("EP") or []))
        pages = f"{sp}-{ep}" if (sp and ep and ep != sp) else (sp or ep)
        doi = normalize_doi(" ".join(rec.get("DO") or []))
        arxiv_id = ""
        for cand in [*(rec.get("AN") or []), *(rec.get("M1") or []), *(rec.get("UR") or [])]:
            arxiv_id = normalize_arxiv_id(cand)
            if arxiv_id:
                break
        abstract = _clean_line_text(" ".join(rec.get("AB") or rec.get("N2") or []))
        tags = [_clean_line_text(k) for k in (rec.get("KW") or []) if _clean_line_text(k)]
        url = _clean_line_text(" ".join(rec.get("UR") or rec.get("L1") or []))
        bib_key = _clean_line_text(" ".join(rec.get("ID") or []))

        known_tags = {
            "TY", "TI", "T1", "AU", "A1", "PY", "Y1", "DA",
            "JO", "JF", "T2", "JA", "BT", "VL", "IS", "SP", "EP",
            "DO", "AB", "N2", "KW", "UR", "L1", "ID", "AN", "M1", "ER",
        }
        dropped_tags = sorted(t for t in rec if t not in known_tags)
        if dropped_tags:
            warnings.append(
                f"RIS 记录「{(title or doi or f'#{idx_num}')[:40]}」存在未映射标签 {', '.join(dropped_tags)}，已保留核心题录字段。"
            )

        records.append(
            {
                "entry_type": entry_type,
                "title": title,
                "authors": authors,
                "year": year,
                "journal": journal,
                "volume": volume,
                "issue": issue,
                "pages": pages,
                "doi": doi,
                "arxiv_id": arxiv_id,
                "abstract": abstract,
                "tags": tags,
                "oa_pdf_url": url if url.lower().endswith(".pdf") else "",
                "bibtex_key": bib_key,
            }
        )

    for raw_line in text.splitlines():
        line = raw_line.rstrip("\r\n")
        if not line.strip():
            continue
        m = _RIS_TAG_RE.match(line)
        if m:
            tag = m.group(1).upper()
            val = m.group(2).strip()
            if tag == "TY":
                if current is not None:
                    warnings.append("检测到缺少 ER  - 结束符的连续 RIS 记录，已自动封口前一条记录。")
                    _finalize(current, len(records) + 1)
                current = {"TY": [val]}
                last_tag = "TY"
            elif tag == "ER":
                if current is not None:
                    _finalize(current, len(records) + 1)
                    current = None
                last_tag = ""
            elif current is not None:
                current.setdefault(tag, []).append(val)
                last_tag = tag
            else:
                orphan_lines += 1
        elif current is not None and last_tag:
            current[last_tag][-1] = (current[last_tag][-1] + " " + line.strip()).strip()
        else:
            orphan_lines += 1

    if current is not None:
        warnings.append("RIS 末尾记录缺少 ER  - 结束标记，已自动解析保留。")
        _finalize(current, len(records) + 1)
    if orphan_lines > 0:
        warnings.append(f"忽略了 {orphan_lines} 行位于 TY..ER 记录体之外的非 RIS 文本。")

    return records, warnings


def export_papers_to_ris(papers: list[dict[str, Any]]) -> str:
    """Export project papers into standard UTF-8 RIS records (`TY`..`ER`)."""
    blocks: list[str] = []
    for paper in papers:
        etype = str(paper.get("entry_type") or "article").strip().lower()
        ty = _BIBTEX_TO_RIS_TYPE.get(etype, "JOUR")
        lines = [f"TY  - {ty}"]
        title = _safe_ris_value(paper.get("title"))
        if title:
            lines.append(f"TI  - {title}")
        for author in paper.get("authors") or []:
            au = _safe_ris_value(author)
            if au:
                lines.append(f"AU  - {au}")
        if paper.get("year"):
            lines.append(f"PY  - {int(paper['year'])}")
        journal = _safe_ris_value(paper.get("journal"))
        if journal:
            tag = "T2" if etype in _BOOKTITLE_TYPES else "JO"
            lines.append(f"{tag}  - {journal}")
        if paper.get("volume"):
            lines.append(f"VL  - {_safe_ris_value(paper['volume'])}")
        if paper.get("issue"):
            lines.append(f"IS  - {_safe_ris_value(paper['issue'])}")
        pages_raw = _safe_ris_value(paper.get("pages")).replace("--", "-")
        if pages_raw:
            if "-" in pages_raw:
                sp, ep = [p.strip() for p in pages_raw.split("-", 1)]
                if sp:
                    lines.append(f"SP  - {sp}")
                if ep:
                    lines.append(f"EP  - {ep}")
            else:
                lines.append(f"SP  - {pages_raw}")
        doi = normalize_doi(paper.get("doi"))
        if doi:
            lines.append(f"DO  - {doi}")
        if paper.get("arxiv_id"):
            lines.append(f"AN  - arXiv:{_safe_ris_value(paper['arxiv_id'])}")
        abstract = _safe_ris_value(paper.get("abstract"))
        if abstract:
            lines.append(f"AB  - {abstract}")
        for tag_val in paper.get("tags") or []:
            kw = _safe_ris_value(tag_val)
            if kw:
                lines.append(f"KW  - {kw}")
        if paper.get("bibtex_key"):
            lines.append(f"ID  - {_safe_ris_value(paper['bibtex_key'])}")
        if paper.get("oa_pdf_url"):
            lines.append(f"UR  - {_safe_ris_value(paper['oa_pdf_url'])}")
        lines.append("ER  - ")
        blocks.append("\n".join(lines))
    return "\n\n".join(blocks) + ("\n" if blocks else "")


# ---------------------------------------------------------------------------
# Unified Citation Import Orchestrator
# ---------------------------------------------------------------------------

def _detect_citation_format(content: str, fmt: str) -> str:
    clean_fmt = str(fmt or "auto").strip().lower()
    if clean_fmt in {"bib", "bibtex"}:
        return "bibtex"
    if clean_fmt == "ris":
        return "ris"
    if clean_fmt in {"doi", "dois", "doi_list", "arxiv", "identifiers"}:
        return "doi_list"
    if clean_fmt != "auto":
        raise ValueError(f"不支持的题录格式：{fmt!r}（仅支持 auto / bibtex / ris / doi_list）。")

    stripped = (content or "").lstrip("\ufeff \t\r\n")
    if re.search(r"(?m)^TY\s{1,2}-", stripped):
        return "ris"
    if re.search(r"@[A-Za-z]+\s*[{(]", stripped):
        return "bibtex"
    return "doi_list"


def import_citations_to_project(
    project_id: str,
    *,
    content: str = "",
    fmt: str = "auto",
    dois: list[str] | None = None,
    screening_stage: str = "included",
    deduplicate: bool = True,  # P1: 题录导入去重开关 (default True for backward compatibility)
) -> dict[str, Any]:
    """Import BibTeX, RIS, or DOI/arXiv identifier lists atomically into a project's library."""
    stage = str(screening_stage or "included").strip().lower()
    if stage not in pdf_citations_jobs.SCREENING_STAGES:
        raise ValueError(f"无效的 PRISMA 筛选阶段：{screening_stage!r}。")

    text = str(content or "")
    if dois and not text.strip():
        text = "\n".join(str(d) for d in dois if str(d).strip())
        if str(fmt or "auto").strip().lower() == "auto":
            fmt = "doi_list"
    elif dois and text.strip():
        text = text + "\n" + "\n".join(str(d) for d in dois if str(d).strip())

    if not text.strip():
        raise ValueError("导入题录内容不能为空。")

    detected = _detect_citation_format(text, fmt)
    warnings: list[str] = []
    candidates: list[dict[str, Any]] = []
    skipped_count = 0

    if detected == "bibtex":
        raw_entries, parse_warnings = parse_bibtex_with_warnings(text)
        warnings.extend(parse_warnings)
        for ent in raw_entries:
            if not ent.get("title") and not ent.get("doi") and not ent.get("arxiv_id"):
                skipped_count += 1
                warnings.append(f"BibTeX 条目 {ent.get('key') or '(未命名)'} 缺少题名与 DOI/arXiv，已跳过。")
                continue
            candidates.append(
                {
                    "title": ent.get("title") or (f"DOI:{ent['doi']}" if ent.get("doi") else f"arXiv:{ent.get('arxiv_id')}"),
                    "authors": ent.get("authors") or [],
                    "year": _year_from_any(ent.get("year")),
                    "journal": ent.get("venue") or "",
                    "doi": ent.get("doi") or "",
                    "arxiv_id": ent.get("arxiv_id") or "",
                    "abstract": ent.get("abstract") or "",
                    "bibtex_key": ent.get("key") or "",
                    "entry_type": ent.get("entry_type") or "article",
                    "volume": ent.get("volume") or "",
                    "issue": ent.get("issue") or "",
                    "pages": ent.get("pages") or "",
                    "source_type": "search",
                    "fulltext_status": "abstract_only" if ent.get("abstract") else "none",
                    "screening_stage": stage,
                }
            )
    elif detected == "ris":
        raw_entries, parse_warnings = parse_ris_entries(text)
        warnings.extend(parse_warnings)
        for idx, ent in enumerate(raw_entries, 1):
            if not ent.get("title") and not ent.get("doi") and not ent.get("arxiv_id"):
                skipped_count += 1
                warnings.append(f"RIS 第 {idx} 条记录缺少题名与 DOI/arXiv，已跳过。")
                continue
            candidates.append(
                {
                    **ent,
                    "title": ent.get("title") or (f"DOI:{ent['doi']}" if ent.get("doi") else f"arXiv:{ent.get('arxiv_id')}"),
                    "source_type": "search",
                    "fulltext_status": "abstract_only" if ent.get("abstract") else "none",
                    "screening_stage": stage,
                }
            )
    else:
        norm_items = normalize_citation_identifiers(text)
        for item in norm_items:
            if item["kind"] == "invalid":
                skipped_count += 1
                warnings.append(item["warning"])
                continue
            if item["kind"] == "doi":
                candidates.append(
                    {
                        "title": f"DOI: {item['normalized']}",
                        "doi": item["normalized"],
                        "entry_type": "article",
                        "source_type": "search",
                        "fulltext_status": "none",
                        "screening_stage": stage,
                    }
                )
            else:
                candidates.append(
                    {
                        "title": f"arXiv: {item['normalized']}",
                        "arxiv_id": item["normalized"],
                        "entry_type": "misc",
                        "source_type": "search",
                        "fulltext_status": "none",
                        "screening_stage": stage,
                    }
                )

    imported_papers: list[dict[str, Any]] = []
    duplicate_count = 0
    for cand in candidates:
        saved, action = pdf_citations_jobs.atomic_upsert_project_paper(
            project_id, cand, skip_if_duplicate=deduplicate  # P1: 使用传入的 deduplicate 参数
        )
        if action == "duplicate":
            duplicate_count += 1
            ident = cand.get("doi") or cand.get("arxiv_id") or cand.get("title") or saved.get("id")
            warnings.append(f"检测到重复题录，已跳过：{str(ident)[:80]}")
        else:
            imported_papers.append(saved)

    return {
        "ok": True,
        "format_detected": detected,
        "imported_count": len(imported_papers),
        "duplicate_count": duplicate_count,
        "skipped_count": skipped_count,
        "warnings": warnings,
        "papers": imported_papers,
    }
