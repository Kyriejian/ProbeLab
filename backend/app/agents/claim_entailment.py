"""Claim-level citation entailment verifier for Paper Studio (zero PyTorch dependency).

Pipeline:
1. ``extract_cited_claims(tex_source)``: precisely locates sentences containing
   ``\\cite{}``, ``\\citep{}``, ``\\citet{}``, ``\\autocite{}`` (skipping ``%`` comments,
   preamble, and bibliography) with exact 1-based ``line_no``.
2. ``resolve_cite_keys_to_library(cite_keys, bib_text, project_papers)``: parses BibTeX
   and maps each cite key to ``project_papers`` by strict priority:
   DOI exact match > normalized title similarity >= 0.85 > first-author surname + year.
   Distinguishes ``mapped_with_fulltext``, ``mapped_abstract_only``, ``unmapped_in_library``,
   and ``missing_bib_entry``.
3. ``audit_paper_citations(...)``: dual-track sentence-level entailment audit:
   - Track 1 (100% offline deterministic verifier): lexical + CJK bigram + numeric anchor
     retrieval strictly inside the cited papers' chunks; numeric/unit conflict detection;
     polarity/direction/negation contradiction detection; honest grading
     (``supported`` / ``partial`` / ``contradicted`` / ``unverified_no_fulltext`` / ``missing_bib_entry``).
   - Track 2 (optional structured LLM NLI judge): respects ``local_only`` privacy firewall
     (never invokes ``llm_judge_fn`` when ``local_only=True`` and flags ``privacy_blocked_llm``),
     and enforces a deterministic numeric/polarity conflict guard so LLM cannot silently
     downgrade clear quantitative contradictions.
"""
from __future__ import annotations

import asyncio
import difflib
import json
import re
from typing import Any, Callable

from .. import config, storage
from .privacy import PrivacySession, is_local_url

OFFLINE_CONFIDENCE_CAP = 0.68
OFFLINE_SUPPORTED_RATIONALE_PREFIX = "离线规则一致（未发现数值或否定方向冲突，未经语义模型/人工证实）"


def _parse_bboxes(raw: Any) -> list[Any]:
    if isinstance(raw, list):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return parsed
        except (TypeError, ValueError):
            return []
    return []


def _lookup_chunk_bboxes_from_db(chunk_ids: list[str]) -> dict[str, list[Any]]:
    """Best-effort lookup of ``bbox_json`` from ``paper_chunks`` (compatible with older DBs lacking the column)."""
    clean_ids = [cid for cid in dict.fromkeys(str(c or "").strip() for c in chunk_ids) if cid]
    if not clean_ids:
        return {}
    try:
        with storage.get_conn() as conn:
            cols = {
                str(r[1])
                for r in conn.execute("PRAGMA table_info(paper_chunks)").fetchall()
            }
            if "bbox_json" not in cols:
                return {}
            placeholders = ",".join("?" for _ in clean_ids)
            rows = conn.execute(
                f"SELECT id, bbox_json FROM paper_chunks WHERE id IN ({placeholders})",
                clean_ids,
            ).fetchall()
            out: dict[str, list[Any]] = {}
            for row in rows:
                boxes = _parse_bboxes(row["bbox_json"])
                if boxes:
                    out[str(row["id"])] = boxes
            return out
    except Exception:
        return {}


def _display_verdict_label(verdict: str, verification_mode: str) -> str:
    if verification_mode == "llm_verified":
        return {
            "supported": "语义模型初核一致",
            "partial": "语义模型部分支持",
            "contradicted": "语义模型检出冲突",
            "unverified_no_fulltext": "缺少全文（未核验）",
            "missing_bib_entry": "缺失 BibTeX 条目",
        }.get(verdict, verdict)
    return {
        "supported": "规则一致（非语义证实）",
        "partial": "规则部分匹配（待核对）",
        "contradicted": "规则检出冲突",
        "unverified_no_fulltext": "缺少全文（未核验）",
        "missing_bib_entry": "缺失 BibTeX 条目",
    }.get(verdict, verdict)

_CITE_CMD_RE = re.compile(
    r"\\(?:cite|citep|citet|autocite|textcite|parencite|citealp|citealt|citeauthor|citeyear)\*?(?:\[[^\]]*\])*\{([^}]+)\}"
)

_BEGIN_DOC_RE = re.compile(r"\\begin\{document\}")
_END_DOC_RE = re.compile(r"\\end\{document\}")
_BEGIN_BIB_RE = re.compile(r"\\begin\{thebibliography\}")
_END_BIB_RE = re.compile(r"\\end\{thebibliography\}")
_BIB_DIRECTIVE_RE = re.compile(r"^\s*\\(?:bibliography|bibliographystyle|addbibresource)\s*(?:\[[^\]]*\])?\{[^}]*\}\s*$")
_SECTION_CMD_RE = re.compile(
    r"^\s*\\(?:part|chapter|section|subsection|subsubsection|paragraph|subparagraph)\*?\{([^}]*)\}\s*$"
)
_ENV_LINE_RE = re.compile(r"^\s*\\(?:begin|end)\{[^}]*\}(?:\[[^\]]*\])?\s*$")

_CJK_RE = re.compile(r"[\u4e00-\u9fff]")
_LATIN_WORD_RE = re.compile(r"[A-Za-z][A-Za-z0-9\-]*")
_CHEM_FORMULA_RE = re.compile(r"\b(?:[A-Z][a-z]?\d*){2,}\b")

_STOPWORDS_EN = frozenset(
    {
        "the", "a", "an", "and", "or", "but", "of", "in", "on", "at", "to", "for",
        "with", "by", "from", "as", "is", "are", "was", "were", "be", "been", "being",
        "have", "has", "had", "do", "does", "did", "that", "this", "these", "those",
        "it", "its", "their", "our", "his", "her", "we", "they", "which", "who",
        "into", "over", "under", "between", "through", "during", "after", "before",
        "also", "than", "then", "such", "both", "each", "very", "more", "most", "can",
        "may", "might", "will", "would", "could", "should", "using", "used", "based",
        "shown", "show", "shows", "showed", "study", "studies", "paper", "work", "et", "al",
        "reported", "report", "reports", "found", "demonstrated", "observed", "achieved",
    }
)
_STOPWORDS_ZH = frozenset({"的", "了", "在", "是", "和", "与", "为", "对", "中", "及", "等", "该", "其", "被", "将", "通过", "进行", "可以", "表明", "研究", "发现", "报道", "显示"})

# Polarity lexicons (carefully avoid domain-neutral verbs like "degrade"/"降解" or "remove"/"去除")
_POS_POLARITY_EN = re.compile(
    r"\b(?:increas\w*|enhanc\w*|improv\w*|boost\w*|promot\w*|accelerat\w*|outperform\w*|"
    r"superior|higher|greater|elevat\w*|facilitat\w*|strengthen\w*|amplif\w*|synergistic|"
    r"significantly\s+(?:high\w*|great\w*|fast\w*|better|strong\w*)|better\s+than)\b",
    re.IGNORECASE,
)
_NEG_POLARITY_EN = re.compile(
    r"\b(?:decreas\w*|inhibit\w*|suppress\w*|reduc\w*|lower(?:ed|s|ing)?|impair\w*|"
    r"worsen\w*|inferior|declin\w*|diminish\w*|fail(?:ed|s|ing)?|retard\w*|hinder\w*|"
    r"no\s+significant\s+(?:difference|effect|improvement|change|enhancement)|"
    r"no\s+(?:obvious|clear|measurable)\s+(?:effect|difference|improvement|enhancement)|"
    r"negligible\s+(?:effect|change|improvement|enhancement)|unchanged|ineffective)\b",
    re.IGNORECASE,
)
_NEGATION_PREFIX_EN = re.compile(
    r"\b(?:not|no|never|neither|nor|without|did\s+not|does\s+not|do\s+not|cannot|could\s+not|failed?\s+to|unable\s+to)\s+(?:\w+\s+){0,2}$",
    re.IGNORECASE,
)

_POS_POLARITY_ZH = re.compile(
    r"(?:显著(?:提高|提升|增强|促进|改善|增加|高于|优于)|大幅(?:提高|提升|增强|改善)|"
    r"提高|提升|增强|促进|改善|加速|高于|优于|增加|增大|强化|协同增强)"
)
_NEG_POLARITY_ZH = re.compile(
    r"(?:无显著差异|没有显著差异|无明显差异|无显著影响|没有明显影响|无明显效果|无显著提升|无显著提高|"
    r"未能(?:提高|提升|增强|促进|改善)|未(?:提高|提升|增强|促进|改善)|不(?:能|会|会显著)?(?:提高|提升|增强|促进|改善)|"
    r"显著(?:抑制|降低|减少|削弱|下降|低于|劣于)|"
    r"抑制|降低|减少|削弱|阻碍|下降|低于|劣于|恶化|失效|无效)"
)
_NEG_OF_NEG_ZH = re.compile(r"(?:无(?:明显|显著)?抑制|未抑制|没有抑制|解除抑制)")

# Numeric + unit extraction for claim verification
_NUM_UNIT_SPEC = (
    r"%|"
    r"(?:-?\s*fold|times|倍)|"
    r"min\s*(?:\^\{?-1\}?|⁻1|⁻¹)|h\s*(?:\^\{?-1\}?|⁻1|⁻¹)|s\s*(?:\^\{?-1\}?|⁻1|⁻¹)|"
    r"m\s*(?:\^\{?2\}?|²)\s*(?:/\s*g|g\s*(?:\^\{?-1\}?|⁻1|⁻¹))|"
    r"mA\s*(?:/\s*cm\s*(?:\^\{?2\}?|²)|cm\s*(?:\^\{?-2\}?|⁻2|⁻²))|"
    r"kJ\s*(?:/\s*mol|mol\s*(?:\^\{?-1\}?|⁻1|⁻¹))|"
    r"kcal\s*(?:/\s*mol|mol\s*(?:\^\{?-1\}?|⁻1|⁻¹))|"
    r"mg\s*(?:/\s*g|g\s*(?:\^\{?-1\}?|⁻1|⁻¹))|"
    r"mg\s*(?:/\s*L|L\s*(?:\^\{?-1\}?|⁻1|⁻¹))|"
    r"(?:μ|u)g\s*/\s*mL|mmol\s*/\s*g|mol\s*/\s*L|mM|(?:μ|u)M|"
    r"A\s*/\s*g|F\s*/\s*g|keV|MeV|eV|mV|V|nm|(?:μ|u)m|mm|cm|°C|℃|K"
)
_CLAIM_NUM_RE = re.compile(
    rf"(?<![A-Za-z0-9_.])([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*({_NUM_UNIT_SPEC})(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_CLAIM_PVAL_RE = re.compile(
    r"(?<![A-Za-z0-9_])p\s*(<|>|<=|>=|≤|≥|=)\s*(\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_CLAIM_R2_RE = re.compile(
    r"(?<![A-Za-z0-9_])R\s*(?:\^\{?2\}?|²)\s*=\s*(\d+(?:\.\d+)?)(?![A-Za-z0-9_])",
    re.IGNORECASE,
)

_ABBREV_END_RE = re.compile(
    r"(?:\b(?:Fig|Tab|Eq|Ref|al|vs|etc|Dr|Prof|Vol|No|pp|p|e\.g|i\.e|ca|approx)\.$)",
    re.IGNORECASE,
)

_VALID_VERDICTS = frozenset({"supported", "partial", "contradicted"})
_FULLTEXT_STATUSES = frozenset({"ready", "ok", "parsed", "fulltext", "indexed", "complete", "done"})


# ---------------------------------------------------------------------------
# 1. LaTeX citation claim extraction
# ---------------------------------------------------------------------------

def _strip_tex_comment_preserve_line(line: str) -> str:
    """Strip unescaped '%' comments from a single LaTeX line."""
    i = 0
    n = len(line)
    while i < n:
        if line[i] == "%":
            # Count consecutive backslashes immediately before '%'
            bs = 0
            j = i - 1
            while j >= 0 and line[j] == "\\":
                bs += 1
                j -= 1
            if bs % 2 == 0:
                return line[:i]
        i += 1
    return line


def _clean_latex_text(raw: str) -> str:
    """Clean LaTeX commands while keeping numbers, units, chemical formulas, and comparisons."""
    s = raw
    # Remove citation commands themselves
    s = _CITE_CMD_RE.sub("", s)
    # Remove labels/refs markers cleanly
    s = re.sub(r"\\(?:label)\{[^}]*\}", "", s)
    s = re.sub(r"\\(?:ref|eqref|autoref|cref|Cref)\{([^}]*)\}", r"\1", s)
    # Unwrap common formatting commands (iterate to handle simple nesting)
    for _ in range(3):
        prev = s
        s = re.sub(
            r"\\(?:textbf|textit|emph|textrm|textsf|texttt|text|mathrm|mathbf|mathit|underline|ce)\{([^{}]*)\}",
            r"\1",
            s,
        )
        if s == prev:
            break
    # Clean escaped symbols & ties
    s = s.replace("\\%", "%").replace("\\&", "&").replace("\\_", "_").replace("~", " ")
    # Convert inline math delimiters $...$ while preserving formulas/units
    s = re.sub(r"\$([^$]*)\$", lambda m: m.group(1), s)
    # Normalize common math commands
    s = s.replace("\\le", "<=").replace("\\leq", "<=").replace("\\ge", ">=").replace("\\geq", ">=")
    s = s.replace("\\times", "×").replace("\\pm", "±").replace("\\approx", "≈")
    s = s.replace("\\mu", "μ").replace("\\circ", "°").replace("\\degree", "°")
    s = re.sub(r"\\sim\s*", "~", s)
    # Convert ^{...} and _{...}
    s = re.sub(r"\^\{([^}]*)\}", r"^\1", s)
    s = re.sub(r"_\{([^}]*)\}", r"\1", s)
    s = re.sub(r"_(\d)", r"\1", s)
    # Normalize superscript units
    s = s.replace("\u207b\u00b9", "^-1").replace("\u00b2", "^2").replace("\u2212", "-")
    # Drop remaining bare LaTeX commands without braces
    s = re.sub(r"\\[A-Za-z]+\*?(?:\[[^\]]*\])?", " ", s)
    s = s.replace("{", "").replace("}", "")
    s = re.sub(r"\s+([,.;:!?。，；：！？])", r"\1", s)
    s = re.sub(r"\s+", " ", s).strip()
    return s


def _extract_cite_keys_from_text(text: str) -> list[str]:
    keys: list[str] = []
    for m in _CITE_CMD_RE.finditer(text):
        for part in m.group(1).split(","):
            k = part.strip()
            if k and k not in keys:
                keys.append(k)
    return keys


def _split_block_into_sentence_spans(text: str) -> list[tuple[int, int, str]]:
    """Split a paragraph block into sentence spans (start, end, sentence_text)."""
    spans: list[tuple[int, int, str]] = []
    n = len(text)
    start = 0
    i = 0
    while i < n:
        ch = text[i]
        if ch in "。！？；":
            seg = text[start : i + 1]
            if seg.strip():
                lpad = len(seg) - len(seg.lstrip())
                spans.append((start + lpad, i + 1, seg.strip()))
            start = i + 1
        elif ch in ".!?" and (i + 1 == n or text[i + 1].isspace()):
            seg = text[start : i + 1]
            is_decimal = i > 0 and text[i - 1].isdigit() and i + 1 < n and text[i + 1].isdigit()
            is_abbrev = bool(_ABBREV_END_RE.search(seg.strip()))
            if not is_decimal and not is_abbrev:
                if seg.strip():
                    lpad = len(seg) - len(seg.lstrip())
                    spans.append((start + lpad, i + 1, seg.strip()))
                start = i + 1
        i += 1
    tail = text[start:]
    if tail.strip():
        lpad = len(tail) - len(tail.lstrip())
        spans.append((start + lpad, n, tail.strip()))
    return spans


def extract_cited_claims(tex_source: str) -> list[dict[str, Any]]:
    """Extract every sentence containing LaTeX citations with exact 1-based ``line_no``.

    Skips ``%`` comment lines, LaTeX preamble (when ``\\begin{document}`` is present),
    and bibliography blocks.
    """
    if not tex_source:
        return []

    raw_lines = tex_source.splitlines()
    has_begin_doc = any(_BEGIN_DOC_RE.search(_strip_tex_comment_preserve_line(ln)) for ln in raw_lines)
    in_body = not has_begin_doc
    in_bib = False

    # Collect body paragraph buffers as list of (line_no, cleaned_line_text)
    paragraphs: list[list[tuple[int, str]]] = []
    current_para: list[tuple[int, str]] = []

    def _flush_para() -> None:
        nonlocal current_para
        if current_para:
            paragraphs.append(current_para)
            current_para = []

    for line_no, raw_line in enumerate(raw_lines, start=1):
        line = _strip_tex_comment_preserve_line(raw_line)
        if not in_body:
            if _BEGIN_DOC_RE.search(line):
                in_body = True
            continue
        if _END_DOC_RE.search(line):
            _flush_para()
            break
        if _BEGIN_BIB_RE.search(line):
            _flush_para()
            in_bib = True
            continue
        if _END_BIB_RE.search(line):
            in_bib = False
            continue
        if in_bib:
            continue
        if _BIB_DIRECTIVE_RE.match(line):
            _flush_para()
            continue

        stripped = line.strip()
        if not stripped:
            _flush_para()
            continue
        if _SECTION_CMD_RE.match(stripped) or _ENV_LINE_RE.match(stripped):
            _flush_para()
            continue
        # Keep caption/item lines cleanly separated if they start with \item
        if stripped.startswith("\\item"):
            _flush_para()
            stripped = re.sub(r"^\\item(?:\[[^\]]*\])?\s*", "", stripped).strip()
            if not stripped:
                continue

        current_para.append((line_no, stripped))
    _flush_para()

    claims: list[dict[str, Any]] = []
    for para in paragraphs:
        # Join paragraph lines while recording character offset -> 1-based line_no
        joined_parts: list[str] = []
        offset_lines: list[tuple[int, int, int]] = []  # (start_off, end_off, line_no)
        cursor = 0
        for idx, (ln_no, txt) in enumerate(para):
            if idx > 0:
                joined_parts.append(" ")
                cursor += 1
            start_off = cursor
            joined_parts.append(txt)
            cursor += len(txt)
            offset_lines.append((start_off, cursor, ln_no))
        joined = "".join(joined_parts)

        for s_start, s_end, raw_sent in _split_block_into_sentence_spans(joined):
            cite_keys = _extract_cite_keys_from_text(raw_sent)
            if not cite_keys:
                continue
            # Map sentence start to its exact 1-based line number
            line_no = para[0][0]
            for off_s, off_e, ln_no in offset_lines:
                if off_s <= s_start < off_e:
                    line_no = ln_no
                    break
            clean_claim = _clean_latex_text(raw_sent)
            claims.append(
                {
                    "line_no": line_no,
                    "cite_keys": cite_keys,
                    "raw_sentence": raw_sent,
                    "clean_claim": clean_claim,
                }
            )
    return claims


# ---------------------------------------------------------------------------
# 2. BibTeX parsing & project literature library resolution
# ---------------------------------------------------------------------------

def _normalize_doi(raw: str) -> str:
    d = str(raw or "").strip().lower()
    d = re.sub(r"^https?://(?:dx\.)?doi\.org/", "", d)
    d = re.sub(r"^doi:\s*", "", d)
    d = d.strip().rstrip(".,;")
    return d


def _normalize_title(raw: str) -> str:
    t = str(raw or "")
    t = re.sub(r"\\[A-Za-z]+\{([^{}]*)\}", r"\1", t)
    t = re.sub(r"[{}\\\"'`]", "", t)
    t = t.lower()
    t = re.sub(r"[^a-z0-9\u4e00-\u9fff\s]", " ", t)
    return " ".join(t.split())


def _extract_first_author_surname(authors_input: Any) -> str:
    """Extract normalized first-author family name from BibTeX string or author list."""
    if isinstance(authors_input, str):
        s = authors_input.strip()
        if s.startswith("["):
            try:
                parsed = json.loads(s)
                if isinstance(parsed, list):
                    authors_input = parsed
            except Exception:
                pass
    if isinstance(authors_input, list):
        first = str(authors_input[0]).strip() if authors_input else ""
    else:
        raw_str = str(authors_input or "").strip()
        first = re.split(r"\s+and\s+", raw_str, flags=re.IGNORECASE)[0].strip() if raw_str else ""

    if not first:
        return ""
    first = re.sub(r"[{}\\]", "", first).strip()
    # Chinese name: keep first 1-2 chars (or full short name <= 4 chars)
    if _CJK_RE.search(first):
        zh = re.sub(r"[^A-Za-z\u4e00-\u9fff]", "", first)
        return zh[:1] if len(zh) >= 2 else zh
    if "," in first:
        surname_part = first.split(",", 1)[0].strip()
        toks = re.findall(r"[A-Za-z\-']+", surname_part)
        return toks[-1].lower() if toks else ""
    toks = re.findall(r"[A-Za-z\-']+", first)
    return toks[-1].lower() if toks else ""


def _read_bib_value(text: str, pos: int) -> tuple[str, int]:
    """Read a single BibTeX field value starting at ``pos`` (brace, quote, or bare token)."""
    n = len(text)
    while pos < n and text[pos].isspace():
        pos += 1
    if pos >= n:
        return "", pos
    ch = text[pos]
    if ch == "{":
        depth = 1
        pos += 1
        start = pos
        while pos < n and depth > 0:
            if text[pos] == "{":
                depth += 1
            elif text[pos] == "}":
                depth -= 1
            pos += 1
        return text[start : pos - 1].strip(), pos
    if ch == '"':
        pos += 1
        start = pos
        while pos < n:
            if text[pos] == '"' and text[pos - 1] != "\\":
                break
            pos += 1
        return text[start:pos].strip(), min(n, pos + 1)
    start = pos
    while pos < n and text[pos] not in ",}\r\n":
        pos += 1
    return text[start:pos].strip(), pos


def parse_bibtex_entries(bib_text: str) -> dict[str, dict[str, Any]]:
    """Parse BibTeX entries into ``{cite_key: {entry_type, key, title, author, year, doi, ...}}``."""
    entries: dict[str, dict[str, Any]] = {}
    if not bib_text:
        return entries

    n = len(bib_text)
    pos = 0
    while pos < n:
        at = bib_text.find("@", pos)
        if at == -1:
            break
        m = re.match(r"@([A-Za-z]+)\s*([({])", bib_text[at:])
        if not m:
            pos = at + 1
            continue
        entry_type = m.group(1).lower()
        open_ch = m.group(2)
        close_ch = ")" if open_ch == "(" else "}"
        start_body = at + m.end()
        if entry_type in {"comment", "preamble", "string"}:
            pos = start_body
            continue

        # Find matching closing brace/paren for the entire entry
        depth = 1
        cur = start_body
        while cur < n and depth > 0:
            if bib_text[cur] == open_ch:
                depth += 1
            elif bib_text[cur] == close_ch:
                depth -= 1
            cur += 1
        body = bib_text[start_body : cur - 1]
        pos = cur

        comma = body.find(",")
        if comma == -1:
            continue
        cite_key = body[:comma].strip()
        if not cite_key:
            continue

        fields: dict[str, str] = {}
        fpos = comma + 1
        blen = len(body)
        while fpos < blen:
            while fpos < blen and (body[fpos].isspace() or body[fpos] == ","):
                fpos += 1
            if fpos >= blen:
                break
            fm = re.match(r"([A-Za-z0-9_\-]+)\s*=\s*", body[fpos:])
            if not fm:
                break
            fname = fm.group(1).lower()
            fpos += fm.end()
            fval, fpos = _read_bib_value(body, fpos)
            # Support simple string concatenation with '#'
            while fpos < blen and body[fpos].isspace():
                fpos += 1
            while fpos < blen and body[fpos] == "#":
                fpos += 1
                more, fpos = _read_bib_value(body, fpos)
                fval = f"{fval}{more}"
                while fpos < blen and body[fpos].isspace():
                    fpos += 1
            fields[fname] = " ".join(fval.split())

        year_val: int | None = None
        if fields.get("year"):
            ym = re.search(r"\b(19|20)\d{2}\b", fields["year"])
            if ym:
                year_val = int(ym.group(0))

        entries[cite_key] = {
            "key": cite_key,
            "entry_type": entry_type,
            "title": fields.get("title", ""),
            "author": fields.get("author", ""),
            "year": year_val,
            "doi": _normalize_doi(fields.get("doi", "")),
            "journal": fields.get("journal") or fields.get("booktitle") or "",
            "fields": fields,
        }
    return entries


def _paper_authors(paper: dict[str, Any]) -> Any:
    if paper.get("authors"):
        return paper["authors"]
    if paper.get("authors_json"):
        try:
            return json.loads(paper["authors_json"])
        except Exception:
            return paper["authors_json"]
    return paper.get("author") or []


def _paper_id(paper: dict[str, Any]) -> str:
    return str(paper.get("paper_id") or paper.get("id") or "")


def _paper_has_fulltext(paper: dict[str, Any]) -> bool:
    if paper.get("fulltext_status") == "abstract_only":
        return False
    if paper.get("has_fulltext") is True:
        return True
    status = str(paper.get("fulltext_status") or "").strip().lower()
    if status in _FULLTEXT_STATUSES:
        return True
    try:
        if int(paper.get("chunk_count") or 0) > 0:
            return True
    except (TypeError, ValueError):
        pass
    return False


def resolve_cite_keys_to_library(
    cite_keys: list[str],
    bib_text: str,
    project_papers: list[dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    """Map LaTeX ``cite_keys`` via BibTeX to ``project_papers``.

    Priority:
    1. Exact normalized DOI match
    2. Normalized title similarity >= 0.85
    3. First author surname + year match
    """
    bib_entries = parse_bibtex_entries(bib_text)
    doi_index: dict[str, dict[str, Any]] = {}
    paper_meta: list[tuple[dict[str, Any], str, str, int | None]] = []

    for paper in project_papers or []:
        ndoi = _normalize_doi(paper.get("doi", ""))
        if ndoi:
            doi_index[ndoi] = paper
        ntitle = _normalize_title(paper.get("title", ""))
        surname = _extract_first_author_surname(_paper_authors(paper))
        year_raw = paper.get("year")
        year_int: int | None = None
        if year_raw is not None:
            ym = re.search(r"\b(19|20)\d{2}\b", str(year_raw))
            if ym:
                year_int = int(ym.group(0))
        paper_meta.append((paper, ntitle, surname, year_int))

    result: dict[str, dict[str, Any]] = {}
    for key in cite_keys:
        if key not in bib_entries:
            result[key] = {
                "bib_key": key,
                "status": "missing_bib_entry",
                "match_method": None,
                "match_score": 0.0,
                "paper_id": None,
                "title": "",
                "year": None,
                "doi": "",
                "paper": None,
            }
            continue

        entry = bib_entries[key]
        matched_paper: dict[str, Any] | None = None
        match_method: str | None = None
        match_score = 0.0

        # Priority 1: Exact DOI match
        if entry["doi"] and entry["doi"] in doi_index:
            matched_paper = doi_index[entry["doi"]]
            match_method = "doi"
            match_score = 1.0

        # Priority 2: Normalized title similarity >= 0.85
        if matched_paper is None and entry["title"]:
            bib_ntitle = _normalize_title(entry["title"])
            if bib_ntitle:
                best_sim = 0.0
                best_p: dict[str, Any] | None = None
                for paper, p_ntitle, _p_sur, _p_yr in paper_meta:
                    if not p_ntitle:
                        continue
                    sim = difflib.SequenceMatcher(None, bib_ntitle, p_ntitle).ratio()
                    if sim > best_sim:
                        best_sim = sim
                        best_p = paper
                if best_p is not None and best_sim >= 0.85:
                    matched_paper = best_p
                    match_method = "title_similarity"
                    match_score = round(best_sim, 4)

        # Priority 3: First author surname + year match
        if matched_paper is None and entry["author"] and entry["year"] is not None:
            bib_sur = _extract_first_author_surname(entry["author"])
            if bib_sur:
                for paper, _p_ntitle, p_sur, p_yr in paper_meta:
                    if p_sur and p_yr is not None and p_sur == bib_sur and p_yr == entry["year"]:
                        matched_paper = paper
                        match_method = "first_author_year"
                        match_score = 0.80
                        break

        if matched_paper is None:
            result[key] = {
                "bib_key": key,
                "status": "unmapped_in_library",
                "match_method": None,
                "match_score": 0.0,
                "paper_id": None,
                "title": entry["title"],
                "year": entry["year"],
                "doi": entry["doi"],
                "paper": None,
            }
        else:
            status = "mapped_with_fulltext" if _paper_has_fulltext(matched_paper) else "mapped_abstract_only"
            result[key] = {
                "bib_key": key,
                "status": status,
                "match_method": match_method,
                "match_score": match_score,
                "paper_id": _paper_id(matched_paper),
                "title": str(matched_paper.get("title") or entry["title"]),
                "year": matched_paper.get("year") if matched_paper.get("year") is not None else entry["year"],
                "doi": _normalize_doi(matched_paper.get("doi") or entry["doi"]),
                "paper": matched_paper,
            }
    return result


# ---------------------------------------------------------------------------
# 3. Lexical + CJK bigram + numeric anchor retrieval & deterministic NLI
# ---------------------------------------------------------------------------

def _tokenize_hybrid(text: str) -> tuple[set[str], set[str], set[str]]:
    """Return ``(latin_stems, cjk_bigrams, entity_tokens)`` for bilingual retrieval."""
    s = str(text or "")
    latin: set[str] = set()
    for w in _LATIN_WORD_RE.findall(s):
        wl = w.lower()
        if len(wl) <= 1 or wl in _STOPWORDS_EN:
            continue
        latin.add(wl)
        # Light suffix normalization so enhanced/enhances/enhancement match enhance
        for suf in ("ement", "ment", "tion", "ation", "ing", "ed", "es", "s"):
            if len(wl) > len(suf) + 3 and wl.endswith(suf):
                latin.add(wl[: -len(suf)])
                break

    # Preserve chemical formulas and short uppercase acronyms like PMS, RhB, Fe3O4, CO2
    entities: set[str] = set()
    for f in _CHEM_FORMULA_RE.findall(s):
        entities.add(f.lower())
    for ac in re.findall(r"\b[A-Z]{2,6}\b", s):
        if ac.lower() not in {"the", "and", "for", "with", "from"}:
            entities.add(ac.lower())

    # CJK bigrams + meaningful unigrams
    zh_chars = [ch for ch in s if _CJK_RE.match(ch)]
    cjk_bg: set[str] = set()
    for idx in range(len(zh_chars) - 1):
        bg = zh_chars[idx] + zh_chars[idx + 1]
        if bg not in _STOPWORDS_ZH:
            cjk_bg.add(bg)
    if len(zh_chars) == 1 and zh_chars[0] not in _STOPWORDS_ZH:
        cjk_bg.add(zh_chars[0])
    return latin, cjk_bg, entities


def _canonical_unit_dim(unit_raw: str) -> str:
    u = str(unit_raw or "").strip().lower()
    u = re.sub(r"\s+", "", u).replace("{", "").replace("}", "")
    u = u.replace("⁻1", "^-1").replace("⁻2", "^-2").replace("²", "^2").replace("℃", "°c")
    if u == "%":
        return "%"
    if u in {"fold", "-fold", "times", "倍"}:
        return "fold"
    if u.startswith(("min^-1", "min-1")):
        return "min^-1"
    if u.startswith(("h^-1", "h-1")):
        return "h^-1"
    if u.startswith(("s^-1", "s-1")):
        return "s^-1"
    if u in {"m^2/g", "m^2g^-1"}:
        return "m^2/g"
    if u in {"ma/cm^2", "macm^-2"}:
        return "mA/cm^2"
    if u in {"kj/mol", "kjmol^-1"}:
        return "kJ/mol"
    if u in {"kcal/mol", "kcalmol^-1"}:
        return "kcal/mol"
    if u in {"mg/g", "mgg^-1"}:
        return "mg/g"
    if u in {"mg/l", "mgl^-1"}:
        return "mg/L"
    if u in {"μg/ml", "ug/ml"}:
        return "μg/mL"
    if u in {"μm", "um"}:
        return "μm"
    if u in {"°c", "c"}:
        return "°C"
    return u


def _extract_claim_numbers(text: str) -> list[dict[str, Any]]:
    """Extract normalized quantitative measurements ``{value, raw, dim}`` from a sentence."""
    out: list[dict[str, Any]] = []
    seen: set[tuple[float, str]] = set()
    norm_txt = (
        str(text or "")
        .replace("\u207b\u00b9", "^-1")
        .replace("\u207b\u00b2", "^-2")
        .replace("\u00b2", "^2")
        .replace("\u2212", "-")
        .replace("％", "%")
    )
    for m in _CLAIM_NUM_RE.finditer(norm_txt):
        raw_num = m.group(1)
        dim = _canonical_unit_dim(m.group(2))
        try:
            val = float(raw_num)
        except ValueError:
            continue
        key = (val, dim)
        if key in seen:
            continue
        seen.add(key)
        out.append({"value": val, "raw": f"{raw_num}{m.group(2).strip()}", "dim": dim})

    for m in _CLAIM_R2_RE.finditer(norm_txt):
        try:
            val = float(m.group(1))
        except ValueError:
            continue
        key = (val, "R^2")
        if key not in seen:
            seen.add(key)
            out.append({"value": val, "raw": m.group(0).strip(), "dim": "R^2"})

    for m in _CLAIM_PVAL_RE.finditer(norm_txt):
        try:
            val = float(m.group(2))
        except ValueError:
            continue
        key = (val, "p_value")
        if key not in seen:
            seen.add(key)
            out.append({"value": val, "raw": m.group(0).strip(), "dim": "p_value", "op": m.group(1)})
    return out


def _numbers_match(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if a["dim"] != b["dim"]:
        return False
    va, vb = float(a["value"]), float(b["value"])
    diff = abs(va - vb)
    if a["dim"] == "p_value":
        # e.g. p < 0.001 matches p < 0.001 or p = 0.0005
        op_a = a.get("op", "=")
        op_b = b.get("op", "=")
        if op_a in {"<", "<=", "≤"} and vb <= va * 1.05:
            return True
        if op_b in {"<", "<=", "≤"} and va <= vb * 1.05:
            return True
        return diff <= max(0.001, 0.05 * max(abs(va), abs(vb)))
    if a["dim"] == "%":
        return diff <= 0.15 or (max(abs(va), abs(vb)) > 0 and diff / max(abs(va), abs(vb)) <= 0.015)
    if a["dim"] == "fold":
        return diff <= 0.1 or (max(abs(va), abs(vb)) > 0 and diff / max(abs(va), abs(vb)) <= 0.05)
    return diff <= max(1e-6, 0.03 * max(abs(va), abs(vb)))


def _numbers_conflict(a: dict[str, Any], b: dict[str, Any]) -> bool:
    if a["dim"] != b["dim"]:
        return False
    va, vb = float(a["value"]), float(b["value"])
    diff = abs(va - vb)
    denom = max(abs(va), abs(vb), 1e-9)
    if a["dim"] == "%":
        return diff >= 1.5 and (diff / denom) >= 0.05
    if a["dim"] == "fold":
        return diff >= 0.35 and (diff / denom) >= 0.15
    if a["dim"] == "R^2":
        return diff >= 0.05
    if a["dim"] == "p_value":
        op_a = a.get("op", "=")
        # Claim says statistically significant (p < 0.05), evidence says p > 0.05 / p = 0.4
        if op_a in {"<", "<=", "≤"} and vb > max(va * 2.0, 0.05):
            return True
        return False
    return (diff / denom) >= 0.12


def _detect_polarity(text: str) -> tuple[str, str]:
    """Detect unambiguous direction/polarity ('positive' | 'negative' | 'neutral') and cue."""
    s = str(text or "")
    # Mask double-negation Chinese phrases first ("无明显抑制" is not negative)
    s_clean_zh = _NEG_OF_NEG_ZH.sub(" ", s)

    pos_hits = 0
    neg_hits = 0
    pos_cue = ""
    neg_cue = ""

    for m in _NEG_POLARITY_EN.finditer(s):
        neg_hits += 2 if "no significant" in m.group(0).lower() else 1
        if not neg_cue:
            neg_cue = m.group(0).strip()

    for m in _POS_POLARITY_EN.finditer(s):
        prefix = s[max(0, m.start() - 32) : m.start()]
        if _NEGATION_PREFIX_EN.search(prefix):
            neg_hits += 1
            if not neg_cue:
                neg_cue = (prefix.strip().split()[-1] + " " + m.group(0).strip()).strip()
        else:
            pos_hits += 1
            if not pos_cue:
                pos_cue = m.group(0).strip()

    for m in _NEG_POLARITY_ZH.finditer(s_clean_zh):
        cue = m.group(0).strip()
        # Avoid double-counting substrings of a longer matched phrase
        neg_hits += 2 if ("无显著" in cue or "未" in cue) else 1
        if not neg_cue:
            neg_cue = cue

    # Strip already-matched negative Chinese phrases so "未提升" doesn't also score "提升"
    s_pos_zh = _NEG_POLARITY_ZH.sub(" ", s_clean_zh)
    for m in _POS_POLARITY_ZH.finditer(s_pos_zh):
        pos_hits += 1
        if not pos_cue:
            pos_cue = m.group(0).strip()

    if pos_hits > 0 and neg_hits == 0:
        return "positive", pos_cue
    if neg_hits > 0 and pos_hits == 0:
        return "negative", neg_cue
    if neg_hits >= pos_hits + 1:
        return "negative", neg_cue
    if pos_hits >= neg_hits + 2:
        return "positive", pos_cue
    return "neutral", ""


def _split_evidence_sentences(text: str) -> list[str]:
    flat = re.sub(r"\s+", " ", str(text or "")).strip()
    if not flat:
        return []
    spans = _split_block_into_sentence_spans(flat)
    return [s for _a, _b, s in spans if s.strip()]


def _score_candidate(
    claim_tok: tuple[set[str], set[str], set[str]],
    claim_nums: list[dict[str, Any]],
    cand_text: str,
) -> tuple[float, float, int]:
    """Return ``(rank_score, lexical_overlap, shared_terms)``."""
    c_lat, c_bg, c_ent = claim_tok
    e_lat, e_bg, e_ent = _tokenize_hybrid(cand_text)

    shared_lat = c_lat & e_lat
    shared_bg = c_bg & e_bg
    shared_ent = c_ent & e_ent

    denom_lat = len(c_lat) if c_lat else 0
    denom_bg = len(c_bg) if c_bg else 0
    lat_ov = len(shared_lat) / denom_lat if denom_lat else 0.0
    bg_ov = len(shared_bg) / denom_bg if denom_bg else 0.0
    if denom_lat and denom_bg:
        lex_ov = 0.55 * lat_ov + 0.45 * bg_ov
    elif denom_lat:
        lex_ov = lat_ov
    elif denom_bg:
        lex_ov = bg_ov
    else:
        lex_ov = 0.0

    shared_terms = len(shared_lat) + len(shared_bg)
    score = lex_ov * 4.0 + len(shared_ent) * 1.4

    # Numeric anchor bonus (prefer exact matches, also surface same-dimension conflicts!)
    e_nums = _extract_claim_numbers(cand_text)
    if claim_nums and e_nums and (shared_terms > 0 or shared_ent or (not c_lat and not c_bg)):
        for cn in claim_nums:
            if any(_numbers_match(cn, en) for en in e_nums):
                score += 2.2
            elif any(cn["dim"] == en["dim"] for en in e_nums):
                score += 1.6

    # Soft penalty when uppercase acronym/formula entities are not all verbatim in candidate
    # (allows acronym-to-full-name recall like "PMS" <-> "peroxymonosulfate" while ranking exact matches higher).
    if c_ent and not c_ent.issubset(e_ent):
        ent_ratio = len(shared_ent) / len(c_ent)
        soft_factor = 0.45 + 0.55 * ent_ratio
        score *= soft_factor
    return score, lex_ov, shared_terms


def _retrieve_top_evidence(
    claim_text: str,
    candidate_chunks: list[dict[str, Any]],
    top_k: int = 5,
) -> list[dict[str, Any]]:
    claim_tok = _tokenize_hybrid(claim_text)
    label_pattern = r"\b(?i:sample|group|catalyst|material|treatment)\s+([A-Z][0-9]*)(?![\w-])"
    labels = set(re.findall(label_pattern, claim_text))
    # In “tetracycline removal efficiency”, the analyte qualifies the measurement.
    analyte_pattern = r"(?<!\S)([a-zA-Z][\w-]*)\s+(?:removal|degradation|adsorption)\b"
    generic = _STOPWORDS_EN | {"efficient", "effective", "enhanced", "increased", "high", "low"}
    analytes = set(re.findall(analyte_pattern, claim_text.lower())) - generic
    claim_nums = _extract_claim_numbers(claim_text)
    scored: list[tuple[float, float, int, dict[str, Any]]] = []

    for ch in candidate_chunks:
        sents = _split_evidence_sentences(ch["text"])
        if not sents:
            continue
        for sent in sents:
            # Compare observations within contrastive clauses but display the original sentence.
            clauses = re.split(r";|，而|(?:,?\s+)(?:whereas|while|but)\s+", sent, flags=re.I)
            ranked = [(_score_candidate(claim_tok, claim_nums, clause), clause) for clause in clauses
                      if labels.issubset(re.findall(label_pattern, clause))
                      and (not analytes or analytes.issubset(_LATIN_WORD_RE.findall(clause.lower())))]
            if not ranked:
                continue
            (score, lex_ov, shared_terms), observation = max(ranked, key=lambda pair: pair[0])
            if score <= 0.0:
                continue
            scored.append(
                (
                    score,
                    lex_ov,
                    shared_terms,
                    {
                        "bib_key": ch["bib_key"],
                        "paper_id": ch["paper_id"],
                        "chunk_id": str(ch.get("chunk_id") or ""),
                        "bboxes": list(ch.get("bboxes") or []),
                        "title": ch["title"],
                        "year": ch["year"],
                        "page_number": int(ch.get("page_number") or 0),
                        "exact_quote": sent,
                        "source_scope": ch["source_scope"],
                        "_observation": observation,
                        "_score": round(score, 4),
                        "_lex_ov": round(lex_ov, 4),
                        "_shared_terms": shared_terms,
                    },
                )
            )

    scored.sort(key=lambda item: (item[0], item[1]), reverse=True)
    # Deduplicate identical quotes
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, int, str]] = set()
    for _sc, _ov, _st, item in scored:
        key = (item["paper_id"], item["page_number"], item["exact_quote"][:100])
        if key in seen:
            continue
        seen.add(key)
        out.append(item)
        if len(out) >= top_k:
            break
    return out


def _deterministic_entailment(
    claim_text: str,
    evidence: list[dict[str, Any]],
) -> dict[str, Any]:
    """Track 1: 100% offline deterministic numeric + polarity entailment verifier."""
    if not evidence:
        return {
            "verdict": "partial",
            "confidence": 0.35,
            "rationale": "已定位到所引文献全文，但未检索到与当前声明句词项/数值高度重合的证据句，建议人工复核。",
            "mismatch_details": [],
            "has_numeric_conflict": False,
            "has_polarity_conflict": False,
        }

    claim_nums = _extract_claim_numbers(claim_text)
    claim_pol, claim_pol_cue = _detect_polarity(claim_text)
    top_ov = max(float(e.get("_lex_ov") or 0.0) for e in evidence)
    top_shared = max(int(e.get("_shared_terms") or 0) for e in evidence)

    mismatches: list[dict[str, Any]] = []
    matched_num_indices: set[int] = set()
    has_numeric_conflict = False
    has_polarity_conflict = False

    # Inspect evidence sentences with meaningful topical overlap
    overlapping_ev = [
        e
        for e in evidence
        if float(e.get("_lex_ov") or 0.0) >= 0.14 or int(e.get("_shared_terms") or 0) >= 2
    ]


    # 1. Numeric/unit consistency check
    for idx, cn in enumerate(claim_nums):
        found_match = False
        conflict_candidates: list[dict[str, Any]] = []
        for ev in overlapping_ev:
            ev_nums = _extract_claim_numbers(ev["_observation"])
            if any(_numbers_match(cn, en) for en in ev_nums):
                found_match = True
                break
            for en in ev_nums:
                if _numbers_conflict(cn, en):
                    conflict_candidates.append(
                        {
                            "type": "numeric_conflict",
                            "dimension": cn["dim"],
                            "claim_value": cn["raw"],
                            "evidence_value": en["raw"],
                            "bib_key": ev["bib_key"],
                            "page_number": ev["page_number"],
                            "quote": ev["exact_quote"],
                        }
                    )
        if found_match:
            matched_num_indices.add(idx)
        elif conflict_candidates:
            has_numeric_conflict = True
            mismatches.append(conflict_candidates[0])

    # 2. Polarity / direction / negation contradiction check
    if claim_pol in {"positive", "negative"}:
        for ev in overlapping_ev:
            # Guard: require solid topical overlap before asserting polarity contradiction
            if float(ev.get("_lex_ov") or 0.0) < 0.18 and int(ev.get("_shared_terms") or 0) < 2:
                continue
            ev_pol, ev_cue = _detect_polarity(ev["_observation"])
            if (claim_pol == "positive" and ev_pol == "negative") or (
                claim_pol == "negative" and ev_pol == "positive"
            ):
                has_polarity_conflict = True
                mismatches.append(
                    {
                        "type": "polarity_conflict",
                        "claim_polarity": claim_pol,
                        "evidence_polarity": ev_pol,
                        "claim_cue": claim_pol_cue,
                        "evidence_cue": ev_cue,
                        "bib_key": ev["bib_key"],
                        "page_number": ev["page_number"],
                        "quote": ev["exact_quote"],
                    }
                )
                break

    # 3. Grade verdict honestly
    if has_numeric_conflict or has_polarity_conflict:
        reasons: list[str] = []
        for mm in mismatches:
            if mm["type"] == "numeric_conflict":
                reasons.append(
                    f"数值冲突：稿件声称 {mm['claim_value']}，但所引文献 {mm['bib_key']} (p.{mm['page_number']}) 同语境原文为 {mm['evidence_value']}"
                )
            elif mm["type"] == "polarity_conflict":
                reasons.append(
                    f"极性/方向矛盾：稿件表述偏 {mm['claim_polarity']}（“{mm['claim_cue']}”），但所引文献 {mm['bib_key']} (p.{mm['page_number']}) 原文偏 {mm['evidence_polarity']}（“{mm['evidence_cue']}”）"
                )
        return {
            "verdict": "contradicted",
            "confidence": OFFLINE_CONFIDENCE_CAP if has_numeric_conflict else 0.66,
            "rationale": "；".join(reasons),
            "mismatch_details": mismatches,
            "has_numeric_conflict": has_numeric_conflict,
            "has_polarity_conflict": has_polarity_conflict,
        }

    if claim_nums:
        if len(matched_num_indices) == len(claim_nums) and (top_ov >= 0.14 or top_shared >= 2):
            ev0 = overlapping_ev[0]
            return {
                "verdict": "supported",
                "confidence": min(OFFLINE_CONFIDENCE_CAP, round(0.58 + 0.10 * min(top_ov, 1.0), 3)),
                "rationale": (
                    f"{OFFLINE_SUPPORTED_RATIONALE_PREFIX}，"
                    f"所引文献 {ev0['bib_key']} (p.{ev0['page_number']}) 匹配 "
                    f"{len(matched_num_indices)}/{len(claim_nums)} 项量化值。"
                ),
                "mismatch_details": [],
                "has_numeric_conflict": False,
                "has_polarity_conflict": False,
            }
        if matched_num_indices:
            missing_vals = [claim_nums[i]["raw"] for i in range(len(claim_nums)) if i not in matched_num_indices]
            return {
                "verdict": "partial",
                "confidence": 0.62,
                "rationale": f"部分数值与原文吻合（{len(matched_num_indices)}/{len(claim_nums)}），以下数值在召回原句中未直接找到：{', '.join(missing_vals)}。",
                "mismatch_details": [
                    {"type": "unmatched_numeric", "claim_value": mv} for mv in missing_vals
                ],
                "has_numeric_conflict": False,
                "has_polarity_conflict": False,
            }
        return {
            "verdict": "partial",
            "confidence": 0.50,
            "rationale": f"主题与所引原文相关，但声明中的量化数值（{', '.join(n['raw'] for n in claim_nums)}）未在召回原句中获得直接证据支持。",
            "mismatch_details": [
                {"type": "unmatched_numeric", "claim_value": n["raw"]} for n in claim_nums
            ],
            "has_numeric_conflict": False,
            "has_polarity_conflict": False,
        }

    # Qualitative claim (no explicit numbers)
    if top_ov >= 0.35 or (top_ov >= 0.25 and top_shared >= 3):
        ev0 = overlapping_ev[0]
        return {
            "verdict": "supported",
            "confidence": min(OFFLINE_CONFIDENCE_CAP, round(0.54 + 0.14 * min(top_ov, 1.0), 3)),
            "rationale": (
                f"{OFFLINE_SUPPORTED_RATIONALE_PREFIX}，"
                f"命中引文 {ev0['bib_key']} (p.{ev0['page_number']}) 词汇规则匹配。"
            ),
            "mismatch_details": [],
            "has_numeric_conflict": False,
            "has_polarity_conflict": False,
        }

    return {
        "verdict": "partial",
        "confidence": 0.55,
        "rationale": "所引原文与声明主题部分相关，但缺乏直接且完整的支撑表述，建议补充页码或核对原文上下文。",
        "mismatch_details": [],
        "has_numeric_conflict": False,
        "has_polarity_conflict": False,
    }


def _strip_private_keys(ev_list: list[dict[str, Any]]) -> list[dict[str, Any]]:
    return [
        {
            "bib_key": e["bib_key"],
            "paper_id": e["paper_id"],
            "chunk_id": str(e.get("chunk_id") or ""),
            "bboxes": list(e.get("bboxes") or []),
            "title": e["title"],
            "year": e["year"],
            "page_number": e["page_number"],
            "exact_quote": e["exact_quote"],
            "source_scope": e["source_scope"],
        }
        for e in ev_list
    ]


# ---------------------------------------------------------------------------
# 4. Main dual-track citation entailment auditor
# ---------------------------------------------------------------------------

def build_llm_citation_judge(
    cfg: config.AppConfig,
    *,
    use_llm: bool,
) -> tuple[Callable[[str, list[dict[str, Any]]], dict[str, Any]] | None, bool]:
    """Shared builder for optional LLM NLI citation judge respecting local_only firewall."""
    is_local_only = cfg.privacy.mode == "local_only"
    if not use_llm:
        return None, is_local_only
    if is_local_only:
        def _blocked_judge(_claim: str, _ev: list[dict[str, Any]]) -> dict[str, Any]:
            raise RuntimeError("LLM judge must never execute in local_only mode.")

        return _blocked_judge, True

    has_chat_model = bool(
        cfg.chat.api_key.strip()
        or (is_local_url(cfg.chat.base_url) and cfg.chat.model.strip())
    )
    if not has_chat_model:
        return None, False

    chat_cfg = cfg.chat

    def _sync_llm_judge(claim_text: str, evidence_items: list[dict[str, Any]]) -> dict[str, Any]:
        from .llm_client import complete_chat

        ev_lines = [
            f"[{idx}] ({ev.get('bib_key')}, p.{ev.get('page_number')}): {ev.get('exact_quote')}"
            for idx, ev in enumerate(evidence_items)
        ]
        prompt = (
            "Verify whether the manuscript claim is entailed by the cited paper quotes.\n"
            f"Claim: {claim_text}\n"
            "Quotes:\n" + "\n".join(ev_lines) + "\n"
            'Reply strictly with JSON: {"verdict":"supported|partial|contradicted","confidence":0.0-1.0,"quote_index":0,"rationale":"..."}'
        )
        resp = asyncio.run(
            complete_chat(
                cfg=chat_cfg,
                messages=[{"role": "user", "content": prompt}],
                stream=False,
                max_tokens=300,
            )
        )
        raw = (resp.text or "").strip()
        m = re.search(r"\{.*\}", raw, re.S)
        return json.loads(m.group(0) if m else raw)

    return _sync_llm_judge, False


def _valid_judgment(response: Any, count: int) -> bool:
    if type(response) is not dict or set(response) != {"verdict", "confidence", "rationale", "quote_index"}:
        return False
    return (
        type(response["verdict"]) is str and response["verdict"] in _VALID_VERDICTS
        and type(response["confidence"]) in (float, int) and 0 <= response["confidence"] <= 1
        and type(response["rationale"]) is str and bool(response["rationale"].strip())
        and type(response["quote_index"]) is int and 0 <= response["quote_index"] < count
    )


def audit_paper_citations(
    tex_source: str,
    bib_text: str,
    project_papers: list[dict[str, Any]],
    paper_chunks_by_id: dict[str, list[dict[str, Any]]],
    *,
    llm_judge_fn: Callable[[str, list[dict[str, Any]]], dict[str, Any]] | None = None,
    local_only: bool = False,
    top_k: int = 5,
) -> dict[str, Any]:
    """Audit every cited LaTeX claim against the cited papers' actual fulltext chunks.

    Honesty & privacy guarantees:
    - Never fabricates ``supported`` when fulltext is missing; returns ``unverified_no_fulltext``
      (or ``missing_bib_entry`` when the BibTeX entry does not exist).
    - When ``local_only=True``, strictly blocks any call to ``llm_judge_fn`` and sets
      ``privacy_blocked_llm=True`` (if a judge function was supplied).
    - Deterministic numeric conflict guard prevents an LLM judge from masking hard
      numeric discrepancies as ``supported`` or ``partial``.
    """
    extracted = extract_cited_claims(tex_source)
    all_keys: list[str] = []
    for cl in extracted:
        for k in cl["cite_keys"]:
            if k not in all_keys:
                all_keys.append(k)

    key_resolution = resolve_cite_keys_to_library(all_keys, bib_text, project_papers)

    privacy = None
    if llm_judge_fn is not None and not local_only:
        try:
            # load_config silently substitutes defaults for a corrupt settings file.
            privacy = config.AppConfig.model_validate_json(config.CONFIG_PATH.read_bytes()).privacy
            local_only = privacy.mode == "local_only"
        except Exception:
            local_only = True
    privacy_blocked_llm = bool(local_only and llm_judge_fn is not None)
    use_llm = bool(llm_judge_fn is not None and not local_only)
    mode = "hybrid_llm" if use_llm else "deterministic_local"

    claims_out: list[dict[str, Any]] = []
    counts = {
        "supported": 0,
        "partial": 0,
        "contradicted": 0,
        "unverified_no_fulltext": 0,
        "missing_bib_entry": 0,
    }

    # Pre-fetch bbox_json from paper_chunks for any chunk_id lacking inline bboxes
    pending_bbox_chunk_ids: list[str] = []
    for raw_list in (paper_chunks_by_id or {}).values():
        for chunk in raw_list or []:
            if not isinstance(chunk, dict):
                continue
            cid = str(chunk.get("id") or chunk.get("chunk_id") or "").strip()
            has_inline = bool(_parse_bboxes(chunk.get("bboxes") if "bboxes" in chunk else chunk.get("bbox_json")))
            if cid and not has_inline:
                pending_bbox_chunk_ids.append(cid)
    db_chunk_bboxes = _lookup_chunk_bboxes_from_db(pending_bbox_chunk_ids)

    for cl in extracted:
        cite_keys = cl["cite_keys"]
        claim_text = cl["clean_claim"]

        # Gather ONLY fulltext chunks from the papers explicitly cited by this sentence
        fulltext_candidates: list[dict[str, Any]] = []
        missing_keys: list[str] = []
        no_fulltext_keys: list[str] = []
        abstract_candidates: list[dict[str, Any]] = []

        for k in cite_keys:
            res = key_resolution.get(k)
            if not res or res["status"] == "missing_bib_entry":
                missing_keys.append(k)
                continue
            pid = res.get("paper_id")
            if not pid:
                no_fulltext_keys.append(k)
                continue
            raw_chunks = (paper_chunks_by_id or {}).get(pid) or []
            base = {"bib_key": k, "paper_id": pid, "title": res["title"], "year": res["year"]}
            has_fulltext = False
            for chunk in raw_chunks:
                scope = str(chunk.get("source_scope") or "").strip().lower()
                text = str(chunk.get("text") or "").strip()
                if not text or scope not in {"fulltext", "abstract"}:
                    continue
                cid = str(chunk.get("id") or chunk.get("chunk_id") or "").strip()
                bboxes = _parse_bboxes(chunk.get("bboxes") if "bboxes" in chunk else chunk.get("bbox_json"))
                if not bboxes and cid:
                    bboxes = db_chunk_bboxes.get(cid, [])
                item = {
                    **base,
                    "chunk_id": cid,
                    "bboxes": bboxes,
                    "source_scope": scope,
                    "text": text,
                    "page_number": int(chunk.get("page_number") or chunk.get("page") or 0),
                }
                if scope == "fulltext":
                    fulltext_candidates.append(item)
                    has_fulltext = True
                else:
                    abstract_candidates.append(item)
            if not has_fulltext:
                no_fulltext_keys.append(k)
                abstract = res["paper"].get("abstract")
                if abstract:
                    abstract_candidates.append(
                        {
                            **base,
                            "chunk_id": "",
                            "bboxes": [],
                            "source_scope": "abstract",
                            "text": abstract,
                            "page_number": 0,
                        }
                    )

        abstract_evidence = _strip_private_keys(_retrieve_top_evidence(claim_text, abstract_candidates, top_k))
        missing_details = ([{"type": "missing_bib_entry", "bib_key": k} for k in missing_keys]
                           + [{"type": "missing_fulltext", "bib_key": k} for k in no_fulltext_keys])

        # Case A: Missing BibTeX entry and no other fulltext evidence
        if not fulltext_candidates and missing_keys and len(missing_keys) == len(cite_keys):
            verdict = "missing_bib_entry"
            counts[verdict] += 1
            claims_out.append(
                {
                    "line_no": cl["line_no"],
                    "cite_keys": cite_keys,
                    "claim_text": claim_text,
                    "verdict": verdict,
                    "verification_mode": "deterministic_rule",
                    "display_verdict_label": _display_verdict_label(verdict, "deterministic_rule"),
                    "confidence": 1.0,
                    "rationale": f"references.bib 中未找到引文键：{', '.join(missing_keys)}，无法关联文献核验。",
                    "mismatch_details": [
                        {"type": "missing_bib_entry", "bib_key": mk} for mk in missing_keys
                    ],
                    "evidence": [],
                }
            )
            continue

        # Case B: No fulltext chunks available for any cited paper -> honest unverified_no_fulltext
        if not fulltext_candidates:
            verdict = "unverified_no_fulltext"
            counts[verdict] += 1
            notes: list[str] = []
            if no_fulltext_keys:
                notes.append(f"项目文献库缺少以下引文的全文分块：{', '.join(no_fulltext_keys)}")
            if abstract_evidence:
                notes.append("摘要仅供定位候选证据。")
            if missing_keys:
                notes.append(f"（且缺少 BibTeX 条目：{', '.join(missing_keys)}）")
            claims_out.append(
                {
                    "line_no": cl["line_no"],
                    "cite_keys": cite_keys,
                    "claim_text": claim_text,
                    "verdict": verdict,
                    "verification_mode": "deterministic_rule",
                    "display_verdict_label": _display_verdict_label(verdict, "deterministic_rule"),
                    "confidence": 0.0,
                    "rationale": "；".join(notes) or "未找到所引论文全文，无法完成句级事实验证。",
                    "mismatch_details": missing_details,
                    "evidence": abstract_evidence,
                }
            )
            continue

        # Retrieve top-K relevant sentences strictly from cited papers
        top_evidence = _retrieve_top_evidence(claim_text, fulltext_candidates, top_k=top_k)
        clean_evidence = _strip_private_keys(top_evidence)
        represented = {ev["bib_key"] for ev in clean_evidence}
        for key in cite_keys:
            if key not in represented and key not in missing_keys and key not in no_fulltext_keys:
                missing_details.append({"type": "no_matching_evidence", "bib_key": key})

        # Track 1: Deterministic fact verifier
        det = _deterministic_entailment(claim_text, top_evidence)
        verdict = det["verdict"]
        confidence = det["confidence"]
        rationale = det["rationale"]
        mismatch_details = list(det["mismatch_details"])
        claim_verification_mode = "deterministic_rule"

        # Track 2: Optional structured LLM NLI judge (strictly skipped when local_only=True)
        if use_llm and llm_judge_fn is not None and clean_evidence:
            try:
                session = PrivacySession(privacy.mode, "llm_judge", False, privacy.restore_in_response)

                def mask(value: Any) -> Any:
                    if value is None:
                        return None
                    text = str(value)
                    masked = session.sanitize_text(text, privacy)
                    return value if type(value) is int and masked == text else masked

                # Mask before LaTeX cleanup, which can otherwise fragment confidential paths.
                safe_claim = mask(_clean_latex_text(mask(_CITE_CMD_RE.sub("", cl["raw_sentence"]))))
                safe_evidence = [{key: mask(value) for key, value in ev.items()} for ev in clean_evidence]
            except Exception:
                privacy_blocked_llm = True
                use_llm = False
                mode = "deterministic_local"
            else:
                try:
                    response = llm_judge_fn(safe_claim, safe_evidence)
                    if _valid_judgment(response, len(clean_evidence)):
                        index = response["quote_index"]
                        chosen = _deterministic_entailment(claim_text, [top_evidence[index]])
                        if det["verdict"] == "contradicted" and (
                            response["verdict"] != "contradicted" or chosen["verdict"] != "contradicted"
                        ):
                            mismatch_details.append({"type": "guard_override", "llm_verdict": response["verdict"]})
                        elif response["verdict"] == "supported" and _extract_claim_numbers(claim_text) and chosen["verdict"] != "supported":
                            mismatch_details.append({"type": "guard_override", "reason": "selected_quote_lacks_numeric_support"})
                        else:
                            verdict = response["verdict"]
                            confidence = round(response["confidence"], 3)
                            rationale = session.restore_text(response["rationale"].strip())
                            clean_evidence.insert(0, clean_evidence.pop(index))
                            claim_verification_mode = "llm_verified"
                except Exception:
                    rationale += "（LLM 复核失败，采用本地结果。）"

        if missing_details:
            mismatch_details.extend(missing_details)
            rationale += "；部分引文缺少可核验的全文证据。"
            if verdict == "supported":
                verdict = "partial"
                confidence = min(confidence, 0.62)
        if claim_verification_mode == "deterministic_rule":
            confidence = min(confidence, OFFLINE_CONFIDENCE_CAP)
        clean_evidence.extend(abstract_evidence)
        counts[verdict] += 1
        claims_out.append(
            {
                "line_no": cl["line_no"],
                "cite_keys": cite_keys,
                "claim_text": claim_text,
                "verdict": verdict,
                "verification_mode": claim_verification_mode,
                "display_verdict_label": _display_verdict_label(verdict, claim_verification_mode),
                "confidence": confidence,
                "rationale": rationale,
                "mismatch_details": mismatch_details,
                "evidence": clean_evidence,
            }
        )

    total_claims = len(claims_out)
    entailment_score = (
        round((counts["supported"] + 0.5 * counts["partial"]) / total_claims, 4)
        if total_claims > 0
        else 0.0
    )
    overall_verification_mode = (
        "llm_verified"
        if any(c.get("verification_mode") == "llm_verified" for c in claims_out)
        else "deterministic_rule"
    )

    return {
        "summary": {
            "total_claims": total_claims,
            "supported": counts["supported"],
            "partial": counts["partial"],
            "contradicted": counts["contradicted"],
            "unverified_no_fulltext": counts["unverified_no_fulltext"],
            "missing_bib_entry": counts["missing_bib_entry"],
            "entailment_score": entailment_score,
        },
        "mode": mode,
        "verification_mode": overall_verification_mode,
        "privacy_blocked_llm": privacy_blocked_llm,
        "key_resolution": {
            k: {kk: vv for kk, vv in v.items() if kk != "paper"}
            for k, v in key_resolution.items()
        },
        "claims": claims_out,
    }
