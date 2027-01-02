"""Layout-aware PDF deep structural parser (zero PyMuPDF / PyTorch hard dependency).

Built on pure ``pypdf`` ``visitor_text`` coordinate extraction + ``numpy`` layout analysis,
with an optional ``fitz`` import hook reserved for future acceleration.

Core capabilities:
1. Two-column / single-column detection via bimodal x-start distribution & gutter scan,
   reconstructing natural reading order (spanning header -> left col -> right col -> spanning footer)
   and supporting mid-page spanning bands (e.g. full-width figures/tables).
2. Cross-page running header/footer & isolated page number stripping (top 8% / bottom 8% bands)
   with full audit trail in ``metadata.stripped_headers_footers``.
3. Chinese & English academic section hierarchy detection (Abstract / 摘要, Introduction / 引言,
   Experimental / Methods / 实验部分, Results and Discussion / 结果与讨论, Conclusion / 结论,
   References / 参考文献, and numbered headings 1., 2.1, 2.1.3).
4. Table extraction (label, caption, page_number, headers, rows, markdown),
   Figure/Fig./图 caption extraction, and quantitative parameter claim extraction
   (%, min^-1, h^-1, m^2/g, mg/g, mg/L, kJ/mol, eV, nm, mV, mA/cm^2, p < ..., R^2 = ..., n = ...).
"""
from __future__ import annotations

import io
import math
import re
import unicodedata
from collections import Counter, defaultdict
from pathlib import Path
from typing import Any

import numpy as np
from pypdf import PdfReader

try:  # Optional acceleration hook; pure pypdf path is always 100% functional.
    import fitz as _fitz  # type: ignore[import-not-found]
except Exception:  # pragma: no cover - optional dependency not installed
    _fitz = None

MAX_PDF_BYTES = 64 * 1024 * 1024
MAX_PAGES = 300
HEADER_ZONE_RATIO = 0.08
FOOTER_ZONE_RATIO = 0.92
# Slight vertical baseline tolerance for PDFs placing text baseline just inside 8%
_ZONE_TOL = 0.008

_CJK_CHAR_RE = re.compile(r"[\u2e80-\u9fff\uf900-\ufaff\u3000-\u303f\uff00-\uffef]")

# Isolated page number patterns: "3", "- 3 -", "Page 3", "p. 3", "3 / 12", "第 3 页"
_ISOLATED_PAGE_NUM_RE = re.compile(
    r"^(?:"
    r"[-–—\[\(]?\s*(?:pages?|p\.?)\s*\d{1,4}(?:\s*(?:/|of)\s*\d{1,4})?\s*[-–—\]\)]?"
    r"|[-–—\[\(]?\s*\d{1,4}(?:\s*/\s*\d{1,4})?\s*[-–—\]\)]?"
    r"|第\s*\d{1,4}\s*页(?:\s*/\s*共\s*\d{1,4}\s*页)?"
    r")$",
    re.IGNORECASE,
)

# Academic section heading patterns
_NAMED_SECTION_RE = re.compile(
    r"^(?:"
    r"(?:abstract|keywords?|key\s+words|introduction|background|related\s+work|"
    r"literature\s+review|experimental(?:\s+(?:section|part|details|procedures?))?|"
    r"materials?\s+and\s+methods?|methods?|methodology|results?\s*(?:and|&)\s*discussions?|"
    r"results?|discussions?|conclusions?(?:\s+and\s+(?:outlook|future\s+work))?|"
    r"summary|acknowledgements?|acknowledgments?|references?|bibliography|"
    r"appendix|supplementary(?:\s+(?:information|material|materials|data))?|"
    r"funding|conflicts?\s+of\s+interest|data\s+availability|author\s+contributions?)"
    r"|"
    r"(?:摘要|摘\s*要|关键词|引言|引\s*言|绪论|研究背景|背景|相关工作|文献综述|"
    r"实验部分|实验方法|实验与方法|材料与方法|研究方法|方法|测试与表征|"
    r"结果与讨论|实验结果与讨论|实验结果|结果|讨论|结论|结论与展望|结\s*论|"
    r"总结与展望|总结|致谢|致\s*谢|参考文献|附录|补充材料|支持信息)"
    r")\s*[:：.]?$",
    re.IGNORECASE,
)

_NUMBERED_SECTION_RE = re.compile(
    r"^(\d+(?:\.\d+){0,3})\.?\s+([A-Za-z\u4e00-\u9fff][^\n]{1,78})$"
)
_CN_NUMBERED_SECTION_RE = re.compile(
    r"^(?:([一二三四五六七八九十]+)、|（([一二三四五六七八九十]+)）|\(([一二三四五六七八九十]+)\))\s*([\u4e00-\u9fffA-Za-z][^\n]{1,50})$"
)

# Table & figure caption patterns
_TABLE_CAPTION_RE = re.compile(
    r"^(?:((?:Table|Tab\.?)\s*(\d+[A-Za-z]?))\s*[.:：\-—]?\s*(.*)|((?:表)\s*(\d+[A-Za-z]?))\s*[.:：\-—]?\s*(.*))$",
    re.IGNORECASE,
)
_FIGURE_CAPTION_RE = re.compile(
    r"^(?:((?:Figure|Fig\.?)\s*(\d+[A-Za-z]?))\s*[.:：\-—]\s*(.*)|((?:图)\s*(\d+[A-Za-z]?))\s*[.:：\-—]?\s*(.*))$",
    re.IGNORECASE,
)

# Quantitative claim patterns
_UNIT_ALT = (
    r"%|"
    r"min\s*(?:\^\{?-1\}?|⁻1|⁻¹)|h\s*(?:\^\{?-1\}?|⁻1|⁻¹)|s\s*(?:\^\{?-1\}?|⁻1|⁻¹)|"
    r"m\s*(?:\^\{?2\}?|²)\s*(?:/\s*g|g\s*(?:\^\{?-1\}?|⁻1|⁻¹))|"
    r"mA\s*(?:/\s*cm\s*(?:\^\{?2\}?|²)|cm\s*(?:\^\{?-2\}?|⁻2|⁻²))|"
    r"kJ\s*(?:/\s*mol|mol\s*(?:\^\{?-1\}?|⁻1|⁻¹))|"
    r"kcal\s*(?:/\s*mol|mol\s*(?:\^\{?-1\}?|⁻1|⁻¹))|"
    r"mg\s*(?:/\s*g|g\s*(?:\^\{?-1\}?|⁻1|⁻¹))|"
    r"mg\s*(?:/\s*L|L\s*(?:\^\{?-1\}?|⁻1|⁻¹))|"
    r"(?:μ|u)g\s*/\s*mL|mmol\s*/\s*g|mol\s*/\s*L|mM|(?:μ|u)M|"
    r"A\s*/\s*g|F\s*/\s*g|"
    r"keV|MeV|eV|mV|V|nm|(?:μ|u)m|mm|cm|°C|℃|K|Ω|ohms?"
)
_QUANT_VALUE_RE = re.compile(
    rf"(?<![A-Za-z0-9_.])([+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)\s*({_UNIT_ALT})(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_P_VALUE_RE = re.compile(
    r"(?<![A-Za-z0-9_])(p\s*(?:<|>|<=|>=|≤|≥|=)\s*\d+(?:\.\d+)?(?:[eE][+-]?\d+)?)(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_R2_VALUE_RE = re.compile(
    r"(?<![A-Za-z0-9_])(R\s*(?:\^\{?2\}?|²)\s*(?:=|≈|≥|>=)?\s*\d+(?:\.\d+)?)(?![A-Za-z0-9_])",
    re.IGNORECASE,
)
_SAMPLE_SIZE_RE = re.compile(
    r"(?<![A-Za-z0-9_])n\s*=\s*(\d+)(?![A-Za-z0-9_.])",
    re.IGNORECASE,
)

# Abbreviations that should NOT end a sentence when splitting English prose
_ABBREV_END_RE = re.compile(
    r"(?:\b(?:Fig|Tab|Eq|Ref|al|vs|etc|Dr|Prof|Vol|No|pp|p|e\.g|i\.e|ca|approx|St|Mr|Ms)\.$)",
    re.IGNORECASE,
)


def _normalize_text_clean(raw: str) -> str:
    """Clean control characters and soft hyphens while keeping unit superscripts readable."""
    if not raw:
        return ""
    text = raw.replace("\x00", "").replace("\ufeff", "").replace("\u00ad", "")
    # Preserve common superscripts as explicit ASCII exponents for consistent parsing
    text = (
        text.replace("\u207b\u00b9", "^-1")
        .replace("\u207b\u00b2", "^-2")
        .replace("\u00b2", "^2")
        .replace("\u00b3", "^3")
        .replace("\u207b", "-")
        .replace("\u2212", "-")
        .replace("\u2264", "<=")
        .replace("\u2265", ">=")
    )
    text = unicodedata.normalize("NFC", text)
    return text


def _normalize_unit(unit: str) -> str:
    """Canonicalize extracted physical units (e.g. 'min ^-1' -> 'min^-1', 'm²/g' -> 'm^2/g')."""
    u = _normalize_text_clean(unit).strip()
    u = re.sub(r"\s+", "", u)
    u = u.replace("{", "").replace("}", "")
    u = u.replace("℃", "°C")
    u = u.replace("m^2g^-1", "m^2/g")
    u = u.replace("mAcm^-2", "mA/cm^2")
    u = u.replace("kJmol^-1", "kJ/mol")
    u = u.replace("kcalmol^-1", "kcal/mol")
    u = u.replace("mgg^-1", "mg/g")
    u = u.replace("mgL^-1", "mg/L")
    u = re.sub(r"^ug/mL$", "μg/mL", u, flags=re.I)
    u = re.sub(r"^um$", "μm", u, flags=re.I)
    u = re.sub(r"^uM$", "μM", u)
    return u


def _estimate_text_width(text: str, font_size: float) -> float:
    """Conservative width estimate in PDF points for a fragment."""
    fs = max(4.0, float(font_size or 10.0))
    width = 0.0
    for ch in text:
        if _CJK_CHAR_RE.match(ch):
            width += fs * 1.0
        elif ch in "ilI.,:;|!`'\" ":
            width += fs * 0.28
        elif ch in "mwMW@#%":
            width += fs * 0.78
        elif ch.isupper():
            width += fs * 0.64
        else:
            width += fs * 0.50
    return width


def _join_fragments(parts: list[str]) -> str:
    """Join horizontally adjacent text fragments with CJK-aware spacing."""
    out = ""
    for raw in parts:
        piece = raw.strip()
        if not piece:
            continue
        if not out:
            out = piece
            continue
        prev = out[-1]
        curr = piece[0]
        if prev.isspace() or curr.isspace():
            out = f"{out.rstrip()} {piece.lstrip()}"
        elif _CJK_CHAR_RE.match(prev) and _CJK_CHAR_RE.match(curr):
            out += piece
        elif curr in ",.;:!?)]}%。，；：！？）】》":
            out += piece
        elif prev in "([{\u201c\u2018（【《":
            out += piece
        else:
            out += f" {piece}"
    return out


def _compose_lines_text(lines: list[dict[str, Any]]) -> str:
    """Join visual lines cleanly, de-hyphenating broken English line-end words."""
    if not lines:
        return ""
    texts = [str(ln["text"]).strip() for ln in lines if str(ln["text"]).strip()]
    raw = "\n".join(texts)
    raw = re.sub(r"(?<=[A-Za-z])-\n(?=[a-z])", "", raw)
    return raw


def _read_pdf_bytes(pdf_path_or_bytes: str | Path | bytes | bytearray | io.BytesIO) -> bytes:
    if isinstance(pdf_path_or_bytes, (bytes, bytearray)):
        raw = bytes(pdf_path_or_bytes)
    elif isinstance(pdf_path_or_bytes, io.BytesIO):
        pos = pdf_path_or_bytes.tell()
        raw = pdf_path_or_bytes.getvalue() if pos == 0 else pdf_path_or_bytes.read()
    elif isinstance(pdf_path_or_bytes, (str, Path)):
        path = Path(pdf_path_or_bytes)
        if not path.is_file():
            raise ValueError(f"PDF file not found: {path}")
        if path.stat().st_size > MAX_PDF_BYTES:
            raise ValueError(f"PDF file exceeds max size limit ({MAX_PDF_BYTES} bytes).")
        raw = path.read_bytes()
    else:
        raise TypeError(f"Unsupported PDF input type: {type(pdf_path_or_bytes).__name__}")

    if not raw or b"%PDF-" not in raw[:1024]:
        raise ValueError("Invalid PDF input: missing %PDF- header.")
    if len(raw) > MAX_PDF_BYTES:
        raise ValueError(f"PDF bytes exceed max size limit ({MAX_PDF_BYTES} bytes).")
    return raw


def _extract_page_fragments(page: Any, page_height: float) -> list[dict[str, Any]]:
    """Extract positioned text fragments from one pypdf page."""
    raw_frags: list[dict[str, Any]] = []

    def _visitor(text: str, cm: Any, tm: Any, _font_dict: Any, font_size: float) -> None:
        if not text:
            return
        cleaned = _normalize_text_clean(text)
        if not cleaned or not cleaned.strip():
            return
        try:
            tm_a, tm_b, _tm_c, _tm_d, tm_e, tm_f = (
                float(tm[0]),
                float(tm[1]),
                float(tm[2]),
                float(tm[3]),
                float(tm[4]),
                float(tm[5]),
            )
            cm_a, cm_b, cm_c, cm_d, cm_e, cm_f = (
                float(cm[0]),
                float(cm[1]),
                float(cm[2]),
                float(cm[3]),
                float(cm[4]),
                float(cm[5]),
            )
        except Exception:
            return

        x = tm_e * cm_a + tm_f * cm_c + cm_e
        y = tm_e * cm_b + tm_f * cm_d + cm_f
        vx = tm_a * cm_a + tm_b * cm_c
        vy = tm_a * cm_b + tm_b * cm_d
        scale = math.hypot(vx, vy)
        base_fs = abs(float(font_size or 10.0))
        eff_fs = base_fs * scale if scale > 1e-3 else base_fs
        if eff_fs < 2.0 or eff_fs > 200.0:
            eff_fs = max(2.0, min(base_fs, 72.0))

        # Split rare multi-line visitor chunks into individual visual lines
        sublines = [s for s in cleaned.splitlines() if s.strip()]
        for idx, sub in enumerate(sublines):
            stripped = sub.strip()
            # Track leading spaces if significant (for rough indentation)
            lead_spaces = len(sub) - len(sub.lstrip(" "))
            x_adj = x + lead_spaces * eff_fs * 0.28
            y_adj = y - idx * eff_fs * 1.2
            y_top = page_height - y_adj
            est_w = _estimate_text_width(stripped, eff_fs)
            raw_frags.append(
                {
                    "text": stripped,
                    "x0": x_adj,
                    "x1": x_adj + est_w,
                    "y_top": y_top,
                    "font_size": round(eff_fs, 2),
                }
            )

    page.extract_text(visitor_text=_visitor)
    return raw_frags


def _group_fragments_into_spans(
    frags: list[dict[str, Any]],
    *,
    gap_threshold_min: float = 16.0,
) -> list[dict[str, Any]]:
    """Cluster same-y fragments into contiguous horizontal spans WITHOUT crossing column gutters.

    Each returned span preserves ``cells`` (sub-fragments separated by table-like gaps)
    so table extraction can recover columns accurately even in single-line PDFs.
    """
    if not frags:
        return []
    ordered = sorted(frags, key=lambda f: (f["y_top"], f["x0"]))
    y_rows: list[list[dict[str, Any]]] = []
    for frag in ordered:
        tol = max(2.8, 0.42 * float(frag["font_size"]))
        if y_rows and abs(frag["y_top"] - y_rows[-1][0]["y_top"]) <= tol:
            y_rows[-1].append(frag)
        else:
            y_rows.append([frag])

    spans: list[dict[str, Any]] = []
    for row in y_rows:
        row.sort(key=lambda f: f["x0"])
        current: list[dict[str, Any]] = [row[0]]
        for frag in row[1:]:
            prev = current[-1]
            fs = max(float(prev["font_size"]), float(frag["font_size"]))
            gap = frag["x0"] - prev["x1"]
            # Large gap splits column/cell spans so two-column lines never concatenate
            if gap > max(gap_threshold_min, 2.2 * fs):
                spans.append(_build_span(current))
                current = [frag]
            else:
                current.append(frag)
        spans.append(_build_span(current))
    return spans


def _build_span(frags: list[dict[str, Any]]) -> dict[str, Any]:
    fs_vals = [float(f["font_size"]) for f in frags]
    text = _join_fragments([f["text"] for f in frags])
    return {
        "text": text,
        "x0": min(float(f["x0"]) for f in frags),
        "x1": max(float(f["x1"]) for f in frags),
        "y_top": float(np.median([f["y_top"] for f in frags])),
        "font_size": round(float(np.median(fs_vals)), 2),
        "cells": [
            {
                "text": f["text"],
                "x0": float(f["x0"]),
                "x1": float(f["x1"]),
                "font_size": float(f["font_size"]),
            }
            for f in frags
        ],
    }


def _merge_spans_into_visual_lines(spans: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Merge spans belonging to the same visual row inside one column/spanning region."""
    if not spans:
        return []
    ordered = sorted(spans, key=lambda s: (s["y_top"], s["x0"]))
    rows: list[list[dict[str, Any]]] = []
    for sp in ordered:
        tol = max(2.8, 0.45 * float(sp["font_size"]))
        if rows and abs(sp["y_top"] - rows[-1][0]["y_top"]) <= tol:
            rows[-1].append(sp)
        else:
            rows.append([sp])

    lines: list[dict[str, Any]] = []
    for row in rows:
        row.sort(key=lambda s: s["x0"])
        if len(row) == 1:
            sp = row[0]
            lines.append(
                {
                    "text": sp["text"],
                    "x0": sp["x0"],
                    "x1": sp["x1"],
                    "y_top": sp["y_top"],
                    "font_size": sp["font_size"],
                    "cells": [{"text": sp["text"], "x0": sp["x0"], "x1": sp["x1"]}],
                }
            )
            continue
        # Preserve multi-column cell boundaries with double spaces when gaps are wide
        parts: list[str] = [row[0]["text"]]
        cells = [{"text": row[0]["text"], "x0": row[0]["x0"], "x1": row[0]["x1"]}]
        for prev, curr in zip(row, row[1:]):
            gap = curr["x0"] - prev["x1"]
            fs = max(float(prev["font_size"]), float(curr["font_size"]))
            sep = "  " if gap > max(10.0, 1.4 * fs) else " "
            parts.append(sep + curr["text"])
            cells.append({"text": curr["text"], "x0": curr["x0"], "x1": curr["x1"]})
        lines.append(
            {
                "text": "".join(parts).strip(),
                "x0": min(s["x0"] for s in row),
                "x1": max(s["x1"] for s in row),
                "y_top": float(np.median([s["y_top"] for s in row])),
                "font_size": round(float(np.median([s["font_size"] for s in row])), 2),
                "cells": cells,
            }
        )
    return lines


def _template_for_hf(text: str) -> str:
    """Digit-masked normalized template for cross-page header/footer matching."""
    t = re.sub(r"\s+", " ", text.strip().lower())
    t = re.sub(r"\d+", "#", t)
    return t


def _strip_headers_and_footers(
    pages_spans: list[list[dict[str, Any]]],
    page_sizes: list[tuple[float, float]],
) -> tuple[list[list[dict[str, Any]]], list[dict[str, Any]]]:
    """Strip isolated page numbers and cross-page repeating headers/footers (top/bottom 8%)."""
    num_pages = len(pages_spans)
    # Build per-page zone line signatures
    header_page_sets: dict[str, set[int]] = defaultdict(set)
    footer_page_sets: dict[str, set[int]] = defaultdict(set)

    # First merge header/footer fragments on each page into full lines per zone
    page_zone_lines: list[tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]] = []
    for p_idx, (spans, (_pw, ph)) in enumerate(zip(pages_spans, page_sizes), start=1):
        h_cut = (HEADER_ZONE_RATIO + _ZONE_TOL) * ph
        f_cut = (FOOTER_ZONE_RATIO - _ZONE_TOL) * ph
        top_spans = [s for s in spans if s["y_top"] <= h_cut]
        bot_spans = [s for s in spans if s["y_top"] >= f_cut]
        mid_spans = [s for s in spans if h_cut < s["y_top"] < f_cut]

        top_lines = _merge_spans_into_visual_lines(top_spans)
        bot_lines = _merge_spans_into_visual_lines(bot_spans)
        for ln in top_lines:
            txt = ln["text"].strip()
            if txt and len(txt) <= 160 and not _ISOLATED_PAGE_NUM_RE.match(txt):
                header_page_sets[_template_for_hf(txt)].add(p_idx)
        for ln in bot_lines:
            txt = ln["text"].strip()
            if txt and len(txt) <= 160 and not _ISOLATED_PAGE_NUM_RE.match(txt):
                footer_page_sets[_template_for_hf(txt)].add(p_idx)
        page_zone_lines.append((top_lines, mid_spans, bot_lines))

    repeating_headers = {k for k, v in header_page_sets.items() if num_pages >= 2 and len(v) >= 2}
    repeating_footers = {k for k, v in footer_page_sets.items() if num_pages >= 2 and len(v) >= 2}

    cleaned_pages: list[list[dict[str, Any]]] = []
    stripped_audit: list[dict[str, Any]] = []

    for p_idx, (top_lines, mid_spans, bot_lines) in enumerate(page_zone_lines, start=1):
        kept: list[dict[str, Any]] = list(mid_spans)
        for ln in top_lines:
            txt = ln["text"].strip()
            if _ISOLATED_PAGE_NUM_RE.match(txt):
                stripped_audit.append(
                    {"page_number": p_idx, "zone": "header", "reason": "isolated_page_number", "text": txt}
                )
            elif _template_for_hf(txt) in repeating_headers:
                stripped_audit.append(
                    {"page_number": p_idx, "zone": "header", "reason": "repeating_header", "text": txt}
                )
            else:
                kept.append(ln)
        for ln in bot_lines:
            txt = ln["text"].strip()
            if _ISOLATED_PAGE_NUM_RE.match(txt):
                stripped_audit.append(
                    {"page_number": p_idx, "zone": "footer", "reason": "isolated_page_number", "text": txt}
                )
            elif _template_for_hf(txt) in repeating_footers:
                stripped_audit.append(
                    {"page_number": p_idx, "zone": "footer", "reason": "repeating_footer", "text": txt}
                )
            else:
                kept.append(ln)
        cleaned_pages.append(kept)

    return cleaned_pages, stripped_audit


def _detect_and_order_page_columns(
    spans: list[dict[str, Any]],
    page_width: float,
    page_height: float,
) -> tuple[bool, list[dict[str, Any]]]:
    """Detect two-column layout and reconstruct natural reading order.

    Returns ``(is_two_column, ordered_lines)`` where each line dict carries
    ``text, x0, x1, y_top, font_size, column, cells``.
    """
    if not spans:
        return False, []

    w = max(200.0, float(page_width or 612.0))
    # First identify spans that clearly span across the page center (title, wide abstract, full-width table)
    non_spanning: list[dict[str, Any]] = []
    wide_spans: list[dict[str, Any]] = []
    for sp in spans:
        width = sp["x1"] - sp["x0"]
        if sp["x0"] < 0.34 * w and sp["x1"] > 0.66 * w and width > 0.42 * w:
            wide_spans.append(sp)
        else:
            non_spanning.append(sp)

    # Group non-spanning spans into horizontal rows to spot 3+ column tables
    # (so a single-column page containing a 3-column table is NOT misclassified
    # as two-column prose, and table rows stay horizontally intact).
    ns_sorted = sorted(non_spanning, key=lambda s: (s["y_top"], s["x0"]))
    ns_rows: list[list[dict[str, Any]]] = []
    for sp in ns_sorted:
        tol = max(2.8, 0.45 * float(sp["font_size"]))
        if ns_rows and abs(sp["y_top"] - ns_rows[-1][0]["y_top"]) <= tol:
            ns_rows[-1].append(sp)
        else:
            ns_rows.append([sp])

    table_like_spans: list[dict[str, Any]] = []
    prose_candidates: list[dict[str, Any]] = []
    for r in ns_rows:
        if len(r) >= 3:
            # 3+ aligned cells on the same row represent tabular data, not 2-col prose
            table_like_spans.extend(r)
        else:
            prose_candidates.extend(r)

    if len(prose_candidates) < 4:
        lines = _merge_spans_into_visual_lines(spans)
        for ln in lines:
            ln["column"] = "single"
        return False, lines

    # Merge any 3+ cell table rows into full-width spanning lines so they stay intact
    # even on pages that genuinely have two-column prose elsewhere.
    table_row_lines = _merge_spans_into_visual_lines(table_like_spans)
    non_spanning = prose_candidates

    # Scan candidate vertical gutter lines around the center band [0.40 * W, 0.60 * W]
    candidates = np.linspace(0.40 * w, 0.60 * w, 41)
    best: tuple[float, float, list[dict[str, Any]], list[dict[str, Any]]] | None = None

    for split_x in candidates:
        sx = float(split_x)
        left_c: list[dict[str, Any]] = []
        right_c: list[dict[str, Any]] = []
        crossing = 0
        for sp in non_spanning:
            # Allow tiny estimate overshoot (up to 4pt) on right edge of left column
            if sp["x1"] <= sx + 4.0 and sp["x0"] < sx - 0.06 * w:
                left_c.append(sp)
            elif sp["x0"] >= sx - 4.0:
                right_c.append(sp)
            else:
                crossing += 1

        if len(left_c) < 2 or len(right_c) < 2:
            continue
        cross_ratio = crossing / max(1, len(non_spanning))
        if cross_ratio > 0.16:
            continue

        left_x0_med = float(np.median([s["x0"] for s in left_c]))
        right_x0_med = float(np.median([s["x0"] for s in right_c]))
        if right_x0_med - left_x0_med < 0.28 * w:
            continue

        # Require meaningful vertical overlap between left and right columns
        l_ys = [s["y_top"] for s in left_c]
        r_ys = [s["y_top"] for s in right_c]
        overlap_lo = max(min(l_ys), min(r_ys))
        overlap_hi = min(max(l_ys), max(r_ys))
        if overlap_hi - overlap_lo < -2.0:
            # No vertical overlap: two separate stacked blocks, not side-by-side columns
            continue

        # Compute bimodal horizontal gutter clearance
        max_l_x1 = float(np.percentile([s["x1"] for s in left_c], 90))
        min_r_x0 = float(np.percentile([s["x0"] for s in right_c], 10))
        gutter_clearance = min_r_x0 - max_l_x1
        # Check same-row pairing (strongest signal of true two-column text)
        paired_rows = 0
        for ls in left_c:
            if any(abs(ls["y_top"] - rs["y_top"]) <= 8.0 for rs in right_c):
                paired_rows += 1
        if paired_rows < 2:
            continue

        balance = min(len(left_c), len(right_c)) / max(len(left_c), len(right_c))
        score = (
            paired_rows * 3.0
            + balance * 4.0
            + max(-5.0, min(gutter_clearance, 40.0)) * 0.15
            - cross_ratio * 15.0
        )
        if best is None or score > best[0]:
            best = (score, sx, left_c, right_c)

    if best is None:
        lines = _merge_spans_into_visual_lines(spans)
        for ln in lines:
            ln["column"] = "single"
        return False, lines

    _score, split_x, left_c, right_c = best

    # Also avoid mistaking a tiny 2-row key/value block for a two-column page when
    # most of the page is wide single-column prose.
    total_non_wide = len(left_c) + len(right_c)
    if wide_spans and len(wide_spans) > total_non_wide * 2.2:
        lines = _merge_spans_into_visual_lines(spans)
        for ln in lines:
            ln["column"] = "single"
        return False, lines

    # Any non-spanning lines that barely crossed split_x go to the column matching their x0 center
    assigned_left = list(left_c)
    assigned_right = list(right_c)
    assigned_ids = {id(s) for s in assigned_left} | {id(s) for s in assigned_right}
    extra_spanning: list[dict[str, Any]] = list(wide_spans)
    for sp in non_spanning:
        if id(sp) in assigned_ids:
            continue
        cx = 0.5 * (sp["x0"] + sp["x1"])
        if sp["x0"] < 0.34 * w and cx < split_x + 0.06 * w:
            assigned_left.append(sp)
        elif sp["x0"] >= split_x - 0.08 * w:
            assigned_right.append(sp)
        else:
            extra_spanning.append(sp)

    # Sort spanning bands top-to-bottom and partition body into bands separated by spanning elements
    spanning_lines = _merge_spans_into_visual_lines(extra_spanning) + table_row_lines
    spanning_lines.sort(key=lambda ln: ln["y_top"])

    # Determine the true two-column vertical extent to distinguish top spanning headers
    # from bottom spanning footers and mid-page full-width items.
    col_y_min = min(s["y_top"] for s in (assigned_left + assigned_right))
    col_y_max = max(s["y_top"] for s in (assigned_left + assigned_right))

    top_band: list[dict[str, Any]] = []
    mid_bands: list[dict[str, Any]] = []
    bot_band: list[dict[str, Any]] = []
    for sl in spanning_lines:
        if sl["y_top"] < col_y_min - 2.0:
            sl["column"] = "span_top"
            top_band.append(sl)
        elif sl["y_top"] > col_y_max + 2.0:
            sl["column"] = "span_bottom"
            bot_band.append(sl)
        else:
            sl["column"] = "span_mid"
            mid_bands.append(sl)

    ordered_lines: list[dict[str, Any]] = list(top_band)
    if not mid_bands:
        l_lines = _merge_spans_into_visual_lines(assigned_left)
        r_lines = _merge_spans_into_visual_lines(assigned_right)
        for ln in l_lines:
            ln["column"] = "left"
        for ln in r_lines:
            ln["column"] = "right"
        ordered_lines.extend(l_lines)
        ordered_lines.extend(r_lines)
    else:
        # Interleave: upper left -> upper right -> mid spanning -> lower left -> lower right
        boundaries = [-1e9] + [m["y_top"] for m in mid_bands] + [1e9]
        for idx in range(len(boundaries) - 1):
            lo, hi = boundaries[idx], boundaries[idx + 1]
            sub_l = [s for s in assigned_left if lo < s["y_top"] < hi]
            sub_r = [s for s in assigned_right if lo < s["y_top"] < hi]
            l_lines = _merge_spans_into_visual_lines(sub_l)
            r_lines = _merge_spans_into_visual_lines(sub_r)
            for ln in l_lines:
                ln["column"] = "left"
            for ln in r_lines:
                ln["column"] = "right"
            ordered_lines.extend(l_lines)
            ordered_lines.extend(r_lines)
            if idx < len(mid_bands):
                ordered_lines.append(mid_bands[idx])

    ordered_lines.extend(bot_band)
    return True, ordered_lines


def _match_section_heading(line: dict[str, Any], median_fs: float) -> tuple[str, int] | None:
    """Detect English or Chinese academic section headings and return ``(title, level)``."""
    text = str(line.get("text") or "").strip()
    if not text or len(text) > 90:
        return None
    # Skip captions, equations, and prose sentences ending in comma/semicolon/period
    if _TABLE_CAPTION_RE.match(text) or _FIGURE_CAPTION_RE.match(text):
        return None
    if text.endswith((",", ";", "，", "；")):
        return None
    if _NAMED_SECTION_RE.match(text):
        return text.rstrip(":：.").strip(), 1

    m_cn = _CN_NUMBERED_SECTION_RE.match(text)
    if m_cn:
        is_sub = bool(m_cn.group(2) or m_cn.group(3))
        title_tail = m_cn.group(4).strip()
        if len(title_tail) <= 45 and not re.search(r"[。！？]", title_tail):
            return text, 2 if is_sub else 1

    m_num = _NUMBERED_SECTION_RE.match(text)
    if m_num:
        num_str = m_num.group(1)
        tail = m_num.group(2).strip()
        # Reject measurements or table values like "2.5 mg/L catalyst" or "1.0 min^-1"
        if re.match(r"^(?:%|mg|kg|g|mL|L|mm|cm|nm|um|μm|mV|eV|kJ|min|h|s|°C|K|M|mM)\b", tail):
            return None
        if tail.endswith(".") and len(tail) > 40:
            return None
        if re.search(r"[。！？=<>≤≥]", tail):
            return None
        # Also verify either font size is >= median * 0.98 or starts with capital / CJK
        fs = float(line.get("font_size") or median_fs)
        if fs < median_fs * 0.85:
            return None
        # Short numbered lines like "1. Introduction" or "2.1 Catalyst Synthesis"
        if len(tail.split()) <= 10 or _CJK_CHAR_RE.search(tail):
            level = min(3, num_str.count(".") + 1)
            return text, level

    return None


def _split_row_into_cells(line: dict[str, Any]) -> list[str]:
    """Split a table line into column cells using PDF coordinates first, then whitespace/pipes."""
    raw_cells = line.get("cells") or []
    if len(raw_cells) >= 2:
        vals = [str(c["text"]).strip() for c in raw_cells if str(c["text"]).strip()]
        if len(vals) >= 2:
            return vals
    txt = str(line.get("text") or "").strip()
    if "|" in txt:
        vals = [p.strip() for p in txt.strip("|").split("|")]
        if len(vals) >= 2 and all(v for v in vals[:2]):
            return vals
    if "\t" in txt:
        vals = [p.strip() for p in txt.split("\t") if p.strip()]
        if len(vals) >= 2:
            return vals
    vals = [p.strip() for p in re.split(r"\s{2,}", txt) if p.strip()]
    if len(vals) >= 2:
        return vals
    return [txt] if txt else []


def _format_markdown_table(headers: list[str], rows: list[list[str]]) -> str:
    if not headers:
        return ""
    width = len(headers)
    clean_headers = [h.replace("|", "\\|") for h in headers]
    sep = ["---"] * width
    lines = [
        "| " + " | ".join(clean_headers) + " |",
        "| " + " | ".join(sep) + " |",
    ]
    for r in rows:
        padded = list(r[:width]) + [""] * max(0, width - len(r))
        lines.append("| " + " | ".join(c.replace("|", "\\|") for c in padded) + " |")
    return "\n".join(lines)


def _extract_tables_and_figures(
    page_number: int,
    ordered_lines: list[dict[str, Any]],
    median_fs: float,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Extract structured tables (with headers, rows, markdown) and figure captions from one page."""
    tables: list[dict[str, Any]] = []
    figures: list[dict[str, Any]] = []
    n = len(ordered_lines)
    i = 0

    while i < n:
        ln = ordered_lines[i]
        txt = str(ln["text"]).strip()

        # Figure caption detection
        fm = _FIGURE_CAPTION_RE.match(txt)
        if fm:
            label = (fm.group(1) or fm.group(4) or "").strip()
            cap_parts = [(fm.group(3) or fm.group(6) or "").strip()]
            col = ln.get("column")
            prev_y = ln["y_top"]
            j = i + 1
            while j < n:
                nxt = ordered_lines[j]
                nxt_txt = str(nxt["text"]).strip()
                if not nxt_txt:
                    break
                if nxt.get("column") != col:
                    break
                if nxt["y_top"] - prev_y > max(20.0, float(ln["font_size"]) * 2.1):
                    break
                if _FIGURE_CAPTION_RE.match(nxt_txt) or _TABLE_CAPTION_RE.match(nxt_txt):
                    break
                if _match_section_heading(nxt, median_fs):
                    break
                # Stop if line ends a clear sentence before jumping significantly in font size
                if float(nxt["font_size"]) > float(ln["font_size"]) + 1.5:
                    break
                cap_parts.append(nxt_txt)
                prev_y = nxt["y_top"]
                j += 1
                if nxt_txt.endswith((".", "。")) and len(" ".join(cap_parts)) > 40:
                    break
            caption = " ".join(p for p in cap_parts if p).strip()
            figures.append(
                {
                    "label": re.sub(r"\s+", " ", label),
                    "caption": caption,
                    "page_number": page_number,
                }
            )
            i = j
            continue

        # Table caption + structured rows detection
        tm = _TABLE_CAPTION_RE.match(txt)
        if tm:
            label = (tm.group(1) or tm.group(4) or "").strip()
            cap_parts = [(tm.group(3) or tm.group(6) or "").strip()]
            col = ln.get("column")
            j = i + 1

            # Allow single-line wrapped caption before tabular rows begin
            while j < n:
                nxt = ordered_lines[j]
                nxt_txt = str(nxt["text"]).strip()
                if not nxt_txt or nxt.get("column") != col:
                    break
                if _TABLE_CAPTION_RE.match(nxt_txt) or _FIGURE_CAPTION_RE.match(nxt_txt):
                    break
                if _match_section_heading(nxt, median_fs):
                    break
                if len(_split_row_into_cells(nxt)) >= 2:
                    break
                if nxt["y_top"] - ordered_lines[j - 1]["y_top"] > max(20.0, float(ln["font_size"]) * 2.2):
                    break
                if len(cap_parts) >= 3:
                    break
                cap_parts.append(nxt_txt)
                j += 1

            raw_rows: list[list[str]] = []
            prev_row_y: float | None = None
            while j < n and len(raw_rows) < 60:
                nxt = ordered_lines[j]
                nxt_txt = str(nxt["text"]).strip()
                if not nxt_txt:
                    break
                if _TABLE_CAPTION_RE.match(nxt_txt) or _FIGURE_CAPTION_RE.match(nxt_txt):
                    break
                if _match_section_heading(nxt, median_fs):
                    break
                if prev_row_y is not None and abs(nxt["y_top"] - prev_row_y) > max(28.0, median_fs * 3.0):
                    break
                cells = _split_row_into_cells(nxt)
                if len(cells) >= 2:
                    # Skip markdown separator rows if present
                    if all(re.fullmatch(r":?-{2,}:?", c) for c in cells):
                        j += 1
                        continue
                    raw_rows.append(cells)
                    prev_row_y = nxt["y_top"]
                    j += 1
                else:
                    # Stop once prose resumes
                    break

            caption = " ".join(p for p in cap_parts if p).strip()
            headers: list[str] = []
            data_rows: list[list[str]] = []
            if raw_rows:
                target_cols = max(len(r) for r in raw_rows)
                headers = list(raw_rows[0]) + [""] * max(0, target_cols - len(raw_rows[0]))
                for r in raw_rows[1:]:
                    data_rows.append(list(r) + [""] * max(0, target_cols - len(r)))
            tables.append(
                {
                    "label": re.sub(r"\s+", " ", label),
                    "caption": caption,
                    "page_number": page_number,
                    "headers": headers,
                    "rows": data_rows,
                    "markdown": _format_markdown_table(headers, data_rows),
                }
            )
            i = j
            continue

        i += 1

    return tables, figures


def _split_sentences(text: str) -> list[str]:
    """Split text into clean sentences preserving decimals and common abbreviations."""
    if not text:
        return []
    # Normalize line breaks into spaces for prose sentence extraction
    flat = re.sub(r"\s*\n+\s*", " ", text).strip()
    if not flat:
        return []
    sents: list[str] = []
    start = 0
    length = len(flat)
    i = 0
    while i < length:
        ch = flat[i]
        if ch in "。！？；":
            seg = flat[start : i + 1].strip()
            if seg:
                sents.append(seg)
            start = i + 1
        elif ch in ".!?" and (i + 1 == length or flat[i + 1].isspace()):
            prev_seg = flat[start : i + 1].strip()
            # Keep decimals (e.g. 0.05) and abbreviations (Fig., et al., p.) intact
            is_decimal = i > 0 and flat[i - 1].isdigit() and i + 1 < length and flat[i + 1].isdigit()
            is_abbrev = bool(_ABBREV_END_RE.search(prev_seg))
            if not is_decimal and not is_abbrev:
                if prev_seg:
                    sents.append(prev_seg)
                start = i + 1
        i += 1
    tail = flat[start:].strip()
    if tail:
        sents.append(tail)
    return sents


def _extract_quantitative_claims(page_number: int, text: str) -> list[dict[str, Any]]:
    """Extract quantitative parameter claims with context sentence, unit, sample size, and p-value."""
    claims: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str, int, str]] = set()
    for sent in _split_sentences(text):
        n_match = _SAMPLE_SIZE_RE.search(sent)
        sample_size = int(n_match.group(1)) if n_match else None
        p_match = _P_VALUE_RE.search(sent)
        p_value = re.sub(r"\s+", " ", p_match.group(1)).strip() if p_match else None

        found_any = False
        for m in _QUANT_VALUE_RE.finditer(sent):
            raw_num = m.group(1)
            unit = _normalize_unit(m.group(2))
            try:
                val = float(raw_num)
            except ValueError:
                continue
            key = (raw_num, unit, page_number, sent[:80])
            if key in seen_keys:
                continue
            seen_keys.add(key)
            found_any = True
            claims.append(
                {
                    "value": val,
                    "raw_number": raw_num,
                    "unit": unit,
                    "sample_size": sample_size,
                    "p_value": p_value,
                    "context_quote": sent,
                    "page_number": page_number,
                }
            )

        # Also capture standalone R^2 statements
        for rm in _R2_VALUE_RE.finditer(sent):
            expr = re.sub(r"\s+", " ", rm.group(1)).strip()
            num_m = re.search(r"\d+(?:\.\d+)?$", expr)
            if not num_m:
                continue
            raw_num = num_m.group(0)
            key = (raw_num, "R^2", page_number, sent[:80])
            if key in seen_keys:
                continue
            seen_keys.add(key)
            found_any = True
            claims.append(
                {
                    "value": float(raw_num),
                    "raw_number": raw_num,
                    "unit": "R^2",
                    "sample_size": sample_size,
                    "p_value": p_value,
                    "context_quote": sent,
                    "page_number": page_number,
                }
            )

        # Capture standalone statistical assertions (p < 0.001 / n = 6) if no unit claim was emitted
        if not found_any and (p_value is not None or sample_size is not None):
            if p_value is not None:
                pm_num = re.search(r"\d+(?:\.\d+)?(?:[eE][+-]?\d+)?$", p_value)
                raw_num = pm_num.group(0) if pm_num else p_value
                claims.append(
                    {
                        "value": float(raw_num) if pm_num else None,
                        "raw_number": raw_num,
                        "unit": "p_value",
                        "sample_size": sample_size,
                        "p_value": p_value,
                        "context_quote": sent,
                        "page_number": page_number,
                    }
                )
            elif sample_size is not None:
                claims.append(
                    {
                        "value": float(sample_size),
                        "raw_number": str(sample_size),
                        "unit": "sample_size",
                        "sample_size": sample_size,
                        "p_value": None,
                        "context_quote": sent,
                        "page_number": page_number,
                    }
                )
    return claims


def _clamp01(value: float) -> float:
    """Clamp a coordinate ratio strictly into [0.0, 1.0]."""
    try:
        num = float(value)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(num):
        return 0.0
    return round(max(0.0, min(1.0, num)), 4)


def _build_page_blocks(
    page_number: int,
    annotated_lines: list[dict[str, Any]],
    page_width: float,
    page_height: float,
    median_fs: float,
) -> list[dict[str, Any]]:
    """Group reading-order lines into layout blocks with normalized top-left bboxes [0, 1]."""
    if not annotated_lines:
        return []
    safe_pw = max(1.0, float(page_width or 612.0))
    safe_ph = max(1.0, float(page_height or 792.0))
    groups: list[list[dict[str, Any]]] = []
    cur: list[dict[str, Any]] = []
    cur_chars = 0

    for item in annotated_lines:
        ln = item["line"]
        txt = str(ln.get("text") or "").strip()
        if not txt:
            continue
        if not cur:
            cur = [item]
            cur_chars = len(txt)
            continue
        prev_item = cur[-1]
        prev_ln = prev_item["line"]
        same_col = ln.get("column") == prev_ln.get("column")
        same_sec = item["section"] == prev_item["section"]
        neither_heading = (not item["is_heading"]) and (not prev_item["is_heading"])
        fs_ref = max(4.0, float(ln.get("font_size") or median_fs), float(prev_ln.get("font_size") or median_fs))
        dy = float(ln["y_top"]) - float(prev_ln["y_top"])
        same_para_gap = -2.0 <= dy <= max(22.0, 2.3 * fs_ref)
        under_budget = len(cur) < 12 and (cur_chars + len(txt)) <= 900
        if same_col and same_sec and neither_heading and same_para_gap and under_budget:
            cur.append(item)
            cur_chars += len(txt) + 1
        else:
            groups.append(cur)
            cur = [item]
            cur_chars = len(txt)
    if cur:
        groups.append(cur)

    blocks: list[dict[str, Any]] = []
    for grp in groups:
        grp_lines = [g["line"] for g in grp]
        block_text = _compose_lines_text(grp_lines).strip()
        if not block_text:
            continue
        x0_pt = min(float(g["x0"]) for g in grp_lines)
        x1_pt = max(float(g["x1"]) for g in grp_lines)
        y0_pt = min(float(g["y_top"]) - 0.85 * max(4.0, float(g.get("font_size") or median_fs)) for g in grp_lines)
        y1_pt = max(float(g["y_top"]) + 0.25 * max(4.0, float(g.get("font_size") or median_fs)) for g in grp_lines)
        nx0 = _clamp01(x0_pt / safe_pw)
        ny0 = _clamp01(y0_pt / safe_ph)
        nx1 = max(nx0, _clamp01(x1_pt / safe_pw))
        ny1 = max(ny0, _clamp01(y1_pt / safe_ph))
        blocks.append(
            {
                "block_id": f"p{page_number}_b{len(blocks) + 1}",
                "page_number": page_number,
                "column": str(grp_lines[0].get("column") or "single"),
                "section": str(grp[0]["section"] or ""),
                "text": block_text,
                "bbox": [nx0, ny0, nx1, ny1],
            }
        )
    return blocks


def parse_pdf_structured(
    pdf_path_or_bytes: str | Path | bytes | bytearray | io.BytesIO,
    include_blocks: bool = True,
) -> dict[str, Any]:
    """Parse a PDF into layout-aware reading order, sections, tables, figures, and quantitative claims.

    Uses pure ``pypdf`` ``visitor_text`` coordinate extraction and ``numpy`` layout analysis
    with zero PyMuPDF / PyTorch hard dependencies.
    """
    raw = _read_pdf_bytes(pdf_path_or_bytes)
    try:
        reader = PdfReader(io.BytesIO(raw))
        if reader.is_encrypted and not reader.decrypt(""):
            raise ValueError("PDF is encrypted and cannot be decrypted without a password.")
        total_pages = len(reader.pages)
        if total_pages < 1 or total_pages > MAX_PAGES:
            raise ValueError(f"Unsupported page count: {total_pages} (allowed: 1..{MAX_PAGES}).")

        page_sizes: list[tuple[float, float]] = []
        raw_page_spans: list[list[dict[str, Any]]] = []
        for page in reader.pages:
            mb = page.mediabox
            pw = float(mb.width or 612.0)
            ph = float(mb.height or 792.0)
            page_sizes.append((pw, ph))
            frags = _extract_page_fragments(page, ph)
            spans = _group_fragments_into_spans(frags)
            raw_page_spans.append(spans)
    except ValueError:
        raise
    except Exception as exc:
        raise ValueError(f"Failed to parse PDF: {exc}") from exc

    # Step 1: Strip running headers/footers and isolated page numbers across pages
    cleaned_pages_spans, stripped_hf = _strip_headers_and_footers(raw_page_spans, page_sizes)

    # Step 2: Detect two-column layouts, rebuild reading order, extract sections/tables/figures/claims
    pages_out: list[dict[str, Any]] = []
    sections_out: list[dict[str, Any]] = []
    tables_out: list[dict[str, Any]] = []
    figures_out: list[dict[str, Any]] = []
    quant_claims_out: list[dict[str, Any]] = []

    current_section: dict[str, Any] | None = None
    two_column_pages = 0

    for p_idx, (spans, (pw, ph)) in enumerate(zip(cleaned_pages_spans, page_sizes), start=1):
        is_two_col, ordered_lines = _detect_and_order_page_columns(spans, pw, ph)
        if is_two_col:
            two_column_pages += 1

        fs_pool = [float(ln["font_size"]) for ln in ordered_lines if ln.get("font_size")]
        median_fs = float(np.median(fs_pool)) if fs_pool else 10.0

        # Tables & figures on this page
        p_tables, p_figures = _extract_tables_and_figures(p_idx, ordered_lines, median_fs)
        tables_out.extend(p_tables)
        figures_out.extend(p_figures)

        # Build sections incrementally across pages in reading order
        page_first_section = current_section["title"] if current_section else ""
        page_has_new_section = False
        annotated_lines: list[dict[str, Any]] = []
        for ln in ordered_lines:
            heading = _match_section_heading(ln, median_fs)
            if heading is not None:
                title, level = heading
                if current_section is not None:
                    current_section["text"] = current_section["text"].strip()
                    sections_out.append(current_section)
                current_section = {
                    "title": title,
                    "level": level,
                    "start_page": p_idx,
                    "end_page": p_idx,
                    "text": "",
                }
                if not page_has_new_section:
                    page_first_section = title
                    page_has_new_section = True
                annotated_lines.append({"line": ln, "section": title, "is_heading": True})
            else:
                line_text = str(ln["text"]).strip()
                if not line_text:
                    continue
                if current_section is None:
                    current_section = {
                        "title": "Preamble",
                        "level": 1,
                        "start_page": p_idx,
                        "end_page": p_idx,
                        "text": line_text,
                    }
                    if not page_first_section:
                        page_first_section = "Preamble"
                else:
                    current_section["end_page"] = p_idx
                    current_section["text"] = (
                        f"{current_section['text']}\n{line_text}"
                        if current_section["text"]
                        else line_text
                    )
                annotated_lines.append(
                    {
                        "line": ln,
                        "section": current_section["title"] if current_section else "",
                        "is_heading": False,
                    }
                )

        page_text = _compose_lines_text(ordered_lines)
        p_claims = _extract_quantitative_claims(p_idx, page_text)
        quant_claims_out.extend(p_claims)

        safe_pw = round(max(1.0, float(pw or 612.0)), 2)
        safe_ph = round(max(1.0, float(ph or 792.0)), 2)
        page_entry: dict[str, Any] = {
            "page_number": p_idx,
            "text": page_text,
            "is_two_column": is_two_col,
            "section": page_first_section,
            "char_count": len(page_text),
            "page_width": safe_pw,
            "page_height": safe_ph,
        }
        if include_blocks:
            page_entry["blocks"] = _build_page_blocks(p_idx, annotated_lines, safe_pw, safe_ph, median_fs)
        pages_out.append(page_entry)

    if current_section is not None:
        current_section["text"] = current_section["text"].strip()
        # Drop empty Preamble if document immediately started with a real heading
        if not (current_section["title"] == "Preamble" and not current_section["text"]):
            sections_out.append(current_section)

    total_chars = sum(p["char_count"] for p in pages_out)
    return {
        "pages": pages_out,
        "sections": sections_out,
        "tables": tables_out,
        "figures": figures_out,
        "quantitative_claims": quant_claims_out,
        "metadata": {
            "page_count": total_pages,
            "engine": "pypdf",
            "fitz_available": _fitz is not None,
            "stripped_headers_footers": stripped_hf,
        },
        "stats": {
            "page_count": total_pages,
            "two_column_pages": two_column_pages,
            "section_count": len(sections_out),
            "table_count": len(tables_out),
            "figure_count": len(figures_out),
            "quantitative_claim_count": len(quant_claims_out),
            "stripped_count": len(stripped_hf),
            "total_chars": total_chars,
        },
    }
