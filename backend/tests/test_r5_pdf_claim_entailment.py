"""Offline unit tests for Round 5 Track 5C:
- Layout-aware PDF structural parser (``app.agents.pdf_struct``)
- Claim-level citation entailment verifier (``app.agents.claim_entailment``)

All test PDFs are generated in-memory using pure ``pypdf`` PDF objects and raw PDF
content streams (no network, no PyMuPDF, no PyTorch).
"""
from __future__ import annotations

import io
from typing import Any

import pytest
from pypdf import PdfWriter
from pypdf.generic import (
    ArrayObject,
    DecodedStreamObject,
    DictionaryObject,
    NameObject,
    NumberObject,
    TextStringObject,
)

from app import config, storage
from app.agents import privacy
from app.agents.claim_entailment import (
    audit_paper_citations,
    extract_cited_claims,
    resolve_cite_keys_to_library,
)
from app.agents.pdf_struct import parse_pdf_structured


# ---------------------------------------------------------------------------
# Pure-pypdf synthetic PDF builders (with real positioned text + Unicode CJK)
# ---------------------------------------------------------------------------

def _pdf_escape(text: str) -> bytes:
    escaped = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)")
    return escaped.encode("latin-1", errors="replace")


def _make_unicode_font(writer: PdfWriter, chars: list[str]) -> tuple[Any, dict[str, int]]:
    """Build a minimal Type0/Identity-H font with a ToUnicode CMap for real CJK extraction."""
    unique_chars = sorted(set(chars))
    char_to_gid = {ch: idx + 1 for idx, ch in enumerate(unique_chars)}

    bf_lines = [
        f"<{gid:04X}> <{ord(ch):04X}>"
        for ch, gid in char_to_gid.items()
    ]
    cmap_str = (
        "/CIDInit /ProcSet findresource begin\n"
        "12 dict begin\n"
        "begincmap\n"
        "/CIDSystemInfo << /Registry (Adobe) /Ordering (UCS) /Supplement 0 >> def\n"
        "/CMapName /Adobe-Identity-UCS def\n"
        "/CMapType 2 def\n"
        "1 begincodespacerange\n"
        "<0000> <FFFF>\n"
        "endcodespacerange\n"
        f"{len(bf_lines)} beginbfchar\n"
        + "\n".join(bf_lines)
        + "\nendbfchar\n"
        "endcmap\n"
        "CMapName currentdict /CMap defineresource pop\n"
        "end\n"
        "end\n"
    )
    cmap_stream = DecodedStreamObject()
    cmap_stream.set_data(cmap_str.encode("ascii"))
    cmap_ref = writer._add_object(cmap_stream)

    cid_font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/CIDFontType2"),
            NameObject("/BaseFont"): NameObject("/SynthCJK"),
            NameObject("/CIDSystemInfo"): DictionaryObject(
                {
                    NameObject("/Registry"): TextStringObject("Adobe"),
                    NameObject("/Ordering"): TextStringObject("Identity"),
                    NameObject("/Supplement"): NumberObject(0),
                }
            ),
            NameObject("/DW"): NumberObject(1000),
        }
    )
    cid_ref = writer._add_object(cid_font)

    type0 = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type0"),
            NameObject("/BaseFont"): NameObject("/SynthCJK"),
            NameObject("/Encoding"): NameObject("/Identity-H"),
            NameObject("/DescendantFonts"): ArrayObject([cid_ref]),
            NameObject("/ToUnicode"): cmap_ref,
        }
    )
    font_ref = writer._add_object(type0)
    return font_ref, char_to_gid


def _build_pdf_bytes(
    pages_items: list[list[tuple[float, float, float, str]]],
    *,
    width: float = 612.0,
    height: float = 792.0,
) -> bytes:
    """Create a real multi-page PDF from positioned text items ``(x, y, font_size, text)``."""
    writer = PdfWriter()

    all_non_latin = [
        ch
        for items in pages_items
        for _x, _y, _fs, txt in items
        for ch in txt
        if ord(ch) > 127
    ]
    use_unicode_font = bool(all_non_latin)

    f1 = writer._add_object(
        DictionaryObject(
            {
                NameObject("/Type"): NameObject("/Font"),
                NameObject("/Subtype"): NameObject("/Type1"),
                NameObject("/BaseFont"): NameObject("/Helvetica"),
            }
        )
    )
    f2_ref = None
    char_map: dict[str, int] = {}
    if use_unicode_font:
        f2_ref, char_map = _make_unicode_font(writer, all_non_latin)

    for items in pages_items:
        page = writer.add_blank_page(width=width, height=height)
        fonts_dict = DictionaryObject({NameObject("/F1"): f1})
        if f2_ref is not None:
            fonts_dict[NameObject("/F2")] = f2_ref
        page[NameObject("/Resources")] = DictionaryObject({NameObject("/Font"): fonts_dict})

        ops: list[bytes] = []
        for x, y, fs, txt in items:
            if any(ord(ch) > 127 for ch in txt) and f2_ref is not None:
                hex_codes = "".join(f"{char_map[ch]:04X}" for ch in txt if ch in char_map)
                # Mix ASCII via F1 if needed — keep simple by mapping all chars present in font
                if all(ch in char_map for ch in txt):
                    ops.append(
                        f"BT /F2 {fs:.1f} Tf 1 0 0 1 {x:.1f} {y:.1f} Tm <{hex_codes}> Tj ET\n".encode("ascii")
                    )
                    continue
                # Split contiguous ASCII vs non-ASCII runs at estimated offsets
                cur_x = x
                i = 0
                while i < len(txt):
                    is_uni = ord(txt[i]) > 127
                    j = i
                    while j < len(txt) and (ord(txt[j]) > 127) == is_uni:
                        j += 1
                    seg = txt[i:j]
                    if is_uni:
                        hc = "".join(f"{char_map[c]:04X}" for c in seg)
                        ops.append(
                            f"BT /F2 {fs:.1f} Tf 1 0 0 1 {cur_x:.1f} {y:.1f} Tm <{hc}> Tj ET\n".encode("ascii")
                        )
                        cur_x += fs * len(seg)
                    else:
                        ops.append(
                            b"BT /F1 "
                            + f"{fs:.1f} Tf 1 0 0 1 {cur_x:.1f} {y:.1f} Tm (".encode("ascii")
                            + _pdf_escape(seg)
                            + b") Tj ET\n"
                        )
                        cur_x += fs * 0.52 * len(seg)
                    i = j
            else:
                ops.append(
                    b"BT /F1 "
                    + f"{fs:.1f} Tf 1 0 0 1 {x:.1f} {y:.1f} Tm (".encode("ascii")
                    + _pdf_escape(txt)
                    + b") Tj ET\n"
                )
        stream = DecodedStreamObject()
        stream.set_data(b"".join(ops))
        page[NameObject("/Contents")] = stream

    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


# ---------------------------------------------------------------------------
# PDF Deep Structural Parser tests (1 - 10)
# ---------------------------------------------------------------------------

def test_two_column_reading_order_no_interleaving():
    # Intentionally emit left & right columns interleaved at identical y coordinates
    items = [
        # Spanning title across top of page
        (90, 700, 14, "Synergistic Peroxymonosulfate Activation by Cobalt Spinel Catalysts"),
        # Row 1 (interleaved left & right)
        (50, 620, 10, "LEFT_A1 first left paragraph line."),
        (330, 620, 10, "RIGHT_B1 first right paragraph line."),
        # Row 2
        (50, 600, 10, "LEFT_A2 second left paragraph line."),
        (330, 600, 10, "RIGHT_B2 second right paragraph line."),
        # Row 3
        (50, 580, 10, "LEFT_A3 third left paragraph line."),
        (330, 580, 10, "RIGHT_B3 third right paragraph line."),
        # Row 4
        (50, 560, 10, "LEFT_A4 fourth left paragraph line."),
        (330, 560, 10, "RIGHT_B4 fourth right paragraph line."),
        # Bottom spanning footer note (inside body zone)
        (90, 480, 10, "SPAN_BOTTOM_END Concluding correspondence note spanning both columns across the width."),
    ]
    pdf_bytes = _build_pdf_bytes([items])
    parsed = parse_pdf_structured(pdf_bytes)

    assert parsed["stats"]["page_count"] == 1
    assert parsed["stats"]["two_column_pages"] == 1
    page = parsed["pages"][0]
    assert page["is_two_column"] is True

    text = page["text"]
    pos_title = text.index("Synergistic Peroxymonosulfate")
    pos_l1 = text.index("LEFT_A1")
    pos_l4 = text.index("LEFT_A4")
    pos_r1 = text.index("RIGHT_B1")
    pos_r4 = text.index("RIGHT_B4")
    pos_bot = text.index("SPAN_BOTTOM_END")

    assert pos_title < pos_l1 < pos_l4 < pos_r1 < pos_r4 < pos_bot
    assert "LEFT_A1 first left paragraph line. RIGHT_B1" not in text


def test_two_column_with_mid_page_spanning_band():
    items = [
        (50, 640, 10, "TOP_LEFT_1 upper left text."),
        (330, 640, 10, "TOP_RIGHT_1 upper right text."),
        (50, 620, 10, "TOP_LEFT_2 upper left continues."),
        (330, 620, 10, "TOP_RIGHT_2 upper right continues."),
        # Full-width spanning mid-page caption
        (70, 560, 10, "MID_SPAN_BANNER Full width schematic comparing reaction pathways across both columns."),
        # Lower two-column band
        (50, 500, 10, "BOT_LEFT_1 lower left text."),
        (330, 500, 10, "BOT_RIGHT_1 lower right text."),
        (50, 480, 10, "BOT_LEFT_2 lower left continues."),
        (330, 480, 10, "BOT_RIGHT_2 lower right continues."),
    ]
    parsed = parse_pdf_structured(_build_pdf_bytes([items]))
    assert parsed["pages"][0]["is_two_column"] is True
    txt = parsed["pages"][0]["text"]
    assert (
        txt.index("TOP_LEFT_1")
        < txt.index("TOP_LEFT_2")
        < txt.index("TOP_RIGHT_1")
        < txt.index("TOP_RIGHT_2")
        < txt.index("MID_SPAN_BANNER")
        < txt.index("BOT_LEFT_1")
        < txt.index("BOT_LEFT_2")
        < txt.index("BOT_RIGHT_1")
        < txt.index("BOT_RIGHT_2")
    )


def test_single_column_layout_detection():
    items = [
        (72, 680, 12, "Introduction"),
        (72, 650, 10, "This single-column manuscript investigates photocatalytic hydrogen evolution over TiO2."),
        (72, 630, 10, "All experiments were conducted under simulated sunlight with triethanolamine scavenger."),
        (72, 610, 10, "Steady hydrogen production rates were recorded every 30 minutes using gas chromatography."),
    ]
    parsed = parse_pdf_structured(_build_pdf_bytes([items]))
    assert parsed["stats"]["two_column_pages"] == 0
    assert parsed["pages"][0]["is_two_column"] is False
    assert "photocatalytic hydrogen evolution" in parsed["pages"][0]["text"]


def test_strip_repeating_headers_footers_and_page_numbers():
    p1 = [
        (72, 762, 9, "Journal of Advanced Catalysis 2026 Vol 45"),  # top 3.8%
        (72, 660, 10, "Body content on page one discussing catalyst activation."),
        (72, 34, 9, "Copyright 2026 Academic Press All Rights Reserved"),  # bottom 4.3%
        (300, 22, 9, "1"),  # isolated page number
    ]
    p2 = [
        (72, 762, 9, "Journal of Advanced Catalysis 2026 Vol 45"),
        (72, 660, 10, "Body content on page two discussing stability cycles."),
        (72, 34, 9, "Copyright 2026 Academic Press All Rights Reserved"),
        (300, 22, 9, "- 2 -"),
    ]
    parsed = parse_pdf_structured(_build_pdf_bytes([p1, p2]))

    for page in parsed["pages"]:
        assert "Journal of Advanced Catalysis" not in page["text"]
        assert "Copyright 2026" not in page["text"]
    assert "Body content on page one" in parsed["pages"][0]["text"]
    assert "Body content on page two" in parsed["pages"][1]["text"]

    stripped = parsed["metadata"]["stripped_headers_footers"]
    reasons = {entry["reason"] for entry in stripped}
    assert "repeating_header" in reasons
    assert "repeating_footer" in reasons
    assert "isolated_page_number" in reasons
    assert len(stripped) == 6


def test_english_section_hierarchy_splitting():
    p1 = [
        (72, 680, 11, "Abstract"),
        (72, 660, 10, "We report a stable cobalt-iron oxide catalyst."),
        (72, 630, 11, "1. Introduction"),
        (72, 610, 10, "Peroxymonosulfate activation degrades organic pollutants."),
        (72, 580, 11, "2. Experimental Section"),
        (72, 560, 10, "Chemicals were purchased at analytical grade."),
        (72, 530, 10, "2.1 Catalyst Preparation"),
        (72, 510, 10, "Precursors were calcined at 450 C for 3 h."),
    ]
    p2 = [
        (72, 680, 11, "3. Results and Discussion"),
        (72, 660, 10, "The BET surface area reached 142.5 m^2/g."),
        (72, 630, 11, "Conclusion"),
        (72, 610, 10, "The prepared catalyst exhibited durable performance."),
        (72, 580, 11, "References"),
        (72, 560, 9, "1. Wang et al., Environ. Sci. Technol. 2025."),
    ]
    parsed = parse_pdf_structured(_build_pdf_bytes([p1, p2]))
    sections = {s["title"]: s for s in parsed["sections"]}

    assert "Abstract" in sections
    assert "1. Introduction" in sections
    assert "2. Experimental Section" in sections
    assert "2.1 Catalyst Preparation" in sections
    assert "3. Results and Discussion" in sections
    assert "Conclusion" in sections
    assert "References" in sections

    assert sections["Abstract"]["level"] == 1
    assert sections["2.1 Catalyst Preparation"]["level"] == 2
    assert sections["3. Results and Discussion"]["start_page"] == 2
    assert "142.5 m^2/g" in sections["3. Results and Discussion"]["text"]


def test_chinese_section_splitting_and_captions():
    p1 = [
        (72, 680, 11, "摘要"),
        (72, 655, 10, "本研究制备了高性能铁酸钴催化剂。"),
        (72, 625, 11, "引言"),
        (72, 600, 10, "高级氧化技术广泛用于水体微污染物降解。"),
        (72, 570, 11, "实验部分"),
        (72, 545, 10, "采用水热法合成样品并在马弗炉煅烧。"),
        (72, 505, 10, "图 1 催化剂制备流程示意图。"),
        (72, 465, 10, "表 1 不同样品的比表面积与降解速率对比"),
        (72, 445, 9, "样品"),
        (220, 445, 9, "比表面积"),
        (360, 445, 9, "去除率"),
        (72, 428, 9, "甲"),
        (220, 428, 9, "85"),
        (360, 428, 9, "72"),
        (72, 411, 9, "乙"),
        (220, 411, 9, "148"),
        (360, 411, 9, "96"),
    ]
    parsed = parse_pdf_structured(_build_pdf_bytes([p1]))
    titles = [s["title"] for s in parsed["sections"]]
    assert "摘要" in titles
    assert "引言" in titles
    assert "实验部分" in titles

    assert len(parsed["figures"]) == 1
    assert parsed["figures"][0]["label"] == "图 1"
    assert "制备流程" in parsed["figures"][0]["caption"]

    assert len(parsed["tables"]) == 1
    tbl = parsed["tables"][0]
    assert tbl["label"] == "表 1"
    assert len(tbl["headers"]) == 3
    assert len(tbl["rows"]) == 2
    assert "| 样品 | 比表面积 | 去除率 |" in tbl["markdown"]


def test_table_and_figure_caption_extraction_english():
    items = [
        (72, 680, 10, "Table 1. Catalytic performance of prepared samples across reaction metrics."),
        (72, 660, 9, "Catalyst"),
        (210, 660, 9, "Area (m^2/g)"),
        (350, 660, 9, "k (min^-1)"),
        (72, 644, 9, "CoFe2O4"),
        (210, 644, 9, "84.2"),
        (350, 644, 9, "0.032"),
        (72, 628, 9, "CoFe2O4-N"),
        (210, 628, 9, "156.8"),
        (350, 628, 9, "0.094"),
        (72, 585, 10, "Prose resumes here describing the catalytic trends in full detail."),
        (72, 530, 10, "Fig. 2. XRD diffraction patterns of pristine and nitrogen-doped"),
        (72, 516, 10, "spinel catalysts after five consecutive reuse cycles."),
    ]
    parsed = parse_pdf_structured(_build_pdf_bytes([items]))

    assert len(parsed["tables"]) == 1
    t = parsed["tables"][0]
    assert t["label"] == "Table 1"
    assert t["page_number"] == 1
    assert t["headers"] == ["Catalyst", "Area (m^2/g)", "k (min^-1)"]
    assert t["rows"] == [
        ["CoFe2O4", "84.2", "0.032"],
        ["CoFe2O4-N", "156.8", "0.094"],
    ]
    assert "| Catalyst | Area (m^2/g) | k (min^-1) |" in t["markdown"]

    assert len(parsed["figures"]) == 1
    fig = parsed["figures"][0]
    assert fig["label"] == "Fig. 2"
    assert "XRD diffraction patterns" in fig["caption"]
    assert "five consecutive reuse cycles." in fig["caption"]


def test_quantitative_claims_extraction_with_units_and_stats():
    p1 = [
        (72, 680, 10, "The catalyst removed 96.4% of tetracycline with k = 0.085 min^-1 (p < 0.001, n = 6)."),
        (72, 658, 10, "Activation energy dropped to 28.4 kJ/mol with surface area 185.2 m^2/g."),
    ]
    p2 = [
        (72, 680, 10, "Adsorption capacity reached 240.5 mg/g at 20 mg/L initial concentration."),
        (72, 658, 10, "Kinetic fitting showed R^2 = 0.996 and overpotential 245 mV at 10 mA/cm^2."),
    ]
    parsed = parse_pdf_structured(_build_pdf_bytes([p1, p2]))
    claims = parsed["quantitative_claims"]
    by_unit = {(c["unit"], c["raw_number"]): c for c in claims}

    assert ("%", "96.4") in by_unit
    c_pct = by_unit[("%", "96.4")]
    assert c_pct["value"] == 96.4
    assert c_pct["sample_size"] == 6
    assert c_pct["p_value"] == "p < 0.001"
    assert c_pct["page_number"] == 1

    assert ("min^-1", "0.085") in by_unit
    assert ("kJ/mol", "28.4") in by_unit
    assert ("m^2/g", "185.2") in by_unit
    assert ("mg/g", "240.5") in by_unit
    assert by_unit[("mg/g", "240.5")]["page_number"] == 2
    assert ("mg/L", "20") in by_unit
    assert ("R^2", "0.996") in by_unit
    assert ("mV", "245") in by_unit
    assert ("mA/cm^2", "10") in by_unit


def test_parse_pdf_invalid_bytes_raises_value_error():
    with pytest.raises(ValueError):
        parse_pdf_structured(b"not a real pdf document")


# ---------------------------------------------------------------------------
# Claim-level citation entailment verifier tests (10 - 18)
# ---------------------------------------------------------------------------

def test_extract_cited_claims_latex_commands_comments_and_lines():
    tex = "\n".join(
        [
            r"\documentclass{article}",
            r"\begin{document}",
            r"% Ignored comment with \cite{ghost2020}",
            r"\section{Introduction}",
            r"CoFe2O4 enhanced removal efficiency to 92.5\% \cite{wang2025,smith2024}.",
            r"Previous work reported low stability \citep{chen2023}.",
            r"As shown by \citet{lee2022}, nitrogen doping lowers energy barriers.",
            r"Surface area reached $180\ \mathrm{m^2/g}$ \autocite{wang2025}.",
            r"\begin{thebibliography}{9}",
            r"\bibitem{wang2025} Should be ignored \cite{ignoreme}.",
            r"\end{thebibliography}",
            r"\end{document}",
        ]
    )
    claims = extract_cited_claims(tex)
    assert len(claims) == 4

    assert claims[0]["line_no"] == 5
    assert claims[0]["cite_keys"] == ["wang2025", "smith2024"]
    assert "92.5%" in claims[0]["clean_claim"]
    assert "\\cite" not in claims[0]["clean_claim"]

    assert claims[1]["line_no"] == 6
    assert claims[1]["cite_keys"] == ["chen2023"]

    assert claims[2]["line_no"] == 7
    assert claims[2]["cite_keys"] == ["lee2022"]

    assert claims[3]["line_no"] == 8
    assert claims[3]["cite_keys"] == ["wang2025"]
    assert "180" in claims[3]["clean_claim"]


def test_resolve_cite_keys_three_tier_matching_and_statuses():
    bib_text = """
@article{doi_hit,
  title = {Completely Different Short Alias Title},
  author = {Alpha, Ann},
  year = {2025},
  doi = {https://doi.org/10.1021/acscatal.5b00001}
}
@article{title_hit,
  title = {Nitrogen Doped Spinel Catalysts for Peroxymonosulfate Activation},
  author = {Beta, Bob},
  year = {2024}
}
@article{author_year_hit,
  title = {Unrelated Subtitle Variation},
  author = {Zhang, Wei and Li, Ming},
  year = {2023}
}
@article{not_in_lib,
  title = {Missing From Project Literature Library},
  author = {Gamma, Gina},
  year = {2022}
}
"""
    project_papers = [
        {
            "id": "p1",
            "title": "Exact DOI Matched Paper",
            "authors": ["Alpha, Ann"],
            "year": 2025,
            "doi": "10.1021/acscatal.5b00001",
            "fulltext_status": "ready",
            "chunk_count": 4,
        },
        {
            "id": "p2",
            "title": "Nitrogen-Doped Spinel Catalysts for Peroxymonosulfate Activation!",
            "authors": ["Other, Dan"],
            "year": 2024,
            "doi": "",
            "fulltext_status": "none",
            "abstract": "Only abstract available.",
            "chunk_count": 0,
        },
        {
            "id": "p3",
            "title": "Electrochemical Reduction Study",
            "authors": ["Wei Zhang", "Hao Sun"],
            "year": 2023,
            "doi": "",
            "fulltext_status": "ready",
            "chunk_count": 2,
        },
    ]
    res = resolve_cite_keys_to_library(
        ["doi_hit", "title_hit", "author_year_hit", "not_in_lib", "missing_key"],
        bib_text,
        project_papers,
    )

    assert res["doi_hit"]["status"] == "mapped_with_fulltext"
    assert res["doi_hit"]["match_method"] == "doi"
    assert res["doi_hit"]["paper_id"] == "p1"

    assert res["title_hit"]["status"] == "mapped_abstract_only"
    assert res["title_hit"]["match_method"] == "title_similarity"
    assert res["title_hit"]["match_score"] >= 0.85
    assert res["title_hit"]["paper_id"] == "p2"

    assert res["author_year_hit"]["status"] == "mapped_with_fulltext"
    assert res["author_year_hit"]["match_method"] == "first_author_year"
    assert res["author_year_hit"]["paper_id"] == "p3"

    assert res["not_in_lib"]["status"] == "unmapped_in_library"
    assert res["missing_key"]["status"] == "missing_bib_entry"


def test_audit_supported_claim_with_exact_numeric_and_direction_match():
    tex = r"CoFe2O4/PMS enhanced tetracycline removal efficiency to 96.4\% within 30 min \cite{wang2025}."
    bib = "@article{wang2025, title={Tetracycline removal}, author={Wang, Lei}, year={2025}, doi={10.1000/w1}}"
    papers = [{"id": "pw1", "title": "Tetracycline removal", "authors": ["Wang, Lei"], "year": 2025, "doi": "10.1000/w1", "fulltext_status": "ready", "chunk_count": 1}]
    chunks = {
        "pw1": [
            {
                "page_number": 4,
                "source_scope": "fulltext",
                "text": "The CoFe2O4/PMS system significantly enhanced tetracycline removal efficiency to 96.4% within 30 min.",
            }
        ]
    }
    report = audit_paper_citations(tex, bib, papers, chunks)
    assert report["mode"] == "deterministic_local"
    assert report["privacy_blocked_llm"] is False
    assert report["summary"]["supported"] == 1
    assert report["summary"]["contradicted"] == 0
    c = report["claims"][0]
    assert c["verdict"] == "supported"
    assert c["evidence"][0]["page_number"] == 4
    assert c["evidence"][0]["bib_key"] == "wang2025"


def test_audit_contradicted_numeric_mismatch_percent_and_fold():
    tex = "\n".join(
        [
            r"The membrane achieved a dye removal efficiency of 98.5\% \cite{li2024}.",
            r"Nitrogen doping enhanced the reaction rate constant by 4.2-fold \cite{li2024}.",
        ]
    )
    bib = "@article{li2024, title={Membrane catalysis}, author={Li, Qian}, year={2024}, doi={10.1000/l1}}"
    papers = [{"id": "pl1", "title": "Membrane catalysis", "authors": ["Li, Qian"], "year": 2024, "doi": "10.1000/l1", "fulltext_status": "ready", "chunk_count": 1}]
    chunks = {
        "pl1": [
            {
                "page_number": 6,
                "source_scope": "fulltext",
                "text": (
                    "The membrane achieved a dye removal efficiency of 62.1% under neutral conditions. "
                    "Nitrogen doping enhanced the reaction rate constant by 1.3-fold compared to pristine samples."
                ),
            }
        ]
    }
    report = audit_paper_citations(tex, bib, papers, chunks)
    assert report["summary"]["total_claims"] == 2
    assert report["summary"]["contradicted"] == 2

    c0, c1 = report["claims"]
    assert c0["verdict"] == "contradicted"
    assert any(m["type"] == "numeric_conflict" and "98.5%" in m["claim_value"] and "62.1%" in m["evidence_value"] for m in c0["mismatch_details"])
    assert c1["verdict"] == "contradicted"
    assert any(m["type"] == "numeric_conflict" and "4.2" in m["claim_value"] and "1.3" in m["evidence_value"] for m in c1["mismatch_details"])


def test_audit_contradicted_polarity_reversal():
    tex = r"Acidic pH strongly enhanced antibiotic degradation rate over Fe3O4 catalyst \cite{kim2024}."
    bib = "@article{kim2024, title={Fe3O4 pH effect}, author={Kim, Min}, year={2024}, doi={10.1000/k1}}"
    papers = [{"id": "pk1", "title": "Fe3O4 pH effect", "authors": ["Kim, Min"], "year": 2024, "doi": "10.1000/k1", "fulltext_status": "ready", "chunk_count": 1}]
    chunks = {
        "pk1": [
            {
                "page_number": 3,
                "source_scope": "fulltext",
                "text": "Acidic pH strongly inhibited antibiotic degradation rate over Fe3O4 catalyst due to surface leaching.",
            }
        ]
    }
    report = audit_paper_citations(tex, bib, papers, chunks)
    assert report["summary"]["contradicted"] == 1
    c = report["claims"][0]
    assert c["verdict"] == "contradicted"
    assert any(m["type"] == "polarity_conflict" for m in c["mismatch_details"])


def test_audit_partial_and_unverified_no_fulltext_and_missing_bib():
    tex = "\n".join(
        [
            r"Graphene oxide supports catalyst dispersion with an efficiency of 88.2\% \cite{full2025}.",
            r"This secondary claim cites an abstract-only paper \cite{abs2024}.",
            r"This third claim cites an unknown key \cite{nowhere2026}.",
        ]
    )
    bib = """
@article{full2025, title={GO dispersion}, author={Zhou, Tao}, year={2025}, doi={10.1000/f1}}
@article{abs2024, title={Abstract only paper}, author={Sun, Yu}, year={2024}, doi={10.1000/a1}}
"""
    papers = [
        {"id": "pf1", "title": "GO dispersion", "authors": ["Zhou, Tao"], "year": 2025, "doi": "10.1000/f1", "fulltext_status": "ready", "chunk_count": 1},
        {"id": "pa1", "title": "Abstract only paper", "authors": ["Sun, Yu"], "year": 2024, "doi": "10.1000/a1", "fulltext_status": "none", "abstract": "It achieved 99% efficiency.", "chunk_count": 0},
    ]
    chunks = {
        "pf1": [
            {
                "page_number": 2,
                "source_scope": "fulltext",
                "text": "Graphene oxide effectively supports catalyst dispersion across aqueous solutions.",
            }
        ],
        "pa1": [
            {
                "page_number": 0,
                "source_scope": "abstract",
                "text": "Abstract text should not masquerade as verified fulltext.",
            }
        ],
    }
    report = audit_paper_citations(tex, bib, papers, chunks)
    assert report["summary"]["total_claims"] == 3
    assert report["summary"]["partial"] == 1
    assert report["summary"]["unverified_no_fulltext"] == 1
    assert report["summary"]["missing_bib_entry"] == 1
    assert report["summary"]["supported"] == 0

    assert report["claims"][0]["verdict"] == "partial"
    assert report["claims"][1]["verdict"] == "unverified_no_fulltext"
    assert report["claims"][2]["verdict"] == "missing_bib_entry"


def test_audit_chinese_claims_and_chinese_fulltext():
    tex = "\n".join(
        [
            r"氮掺杂生物炭显著提升了四环素的去除率，达到 94.2\% \cite{cn2025}。",
            r"投加氯离子显著提高了催化剂对双酚A的降解效率 \cite{cn2025}。",
        ]
    )
    bib = "@article{cn2025, title={氮掺杂生物炭降解研究}, author={王伟}, year={2025}, doi={10.1000/cn1}}"
    papers = [{"id": "pcn1", "title": "氮掺杂生物炭降解研究", "authors": ["王伟"], "year": 2025, "doi": "10.1000/cn1", "fulltext_status": "ready", "chunk_count": 1}]
    chunks = {
        "pcn1": [
            {
                "page_number": 5,
                "source_scope": "fulltext",
                "text": (
                    "实验表明氮掺杂生物炭显著提升了四环素的去除率，达到 94.2%。"
                    "然而投加氯离子对催化剂降解双酚A无显著差异且在高速率段产生明显抑制。"
                ),
            }
        ]
    }
    report = audit_paper_citations(tex, bib, papers, chunks)
    assert report["summary"]["supported"] == 1
    assert report["summary"]["contradicted"] == 1
    assert report["claims"][0]["verdict"] == "supported"
    assert report["claims"][1]["verdict"] == "contradicted"


def test_audit_llm_hybrid_numeric_guard_and_local_only_firewall():
    tex = r"The composite achieved a removal efficiency of 98.5\% \cite{g2025}."
    bib = "@article{g2025, title={Composite study}, author={Gao, Rui}, year={2025}, doi={10.1000/g1}}"
    papers = [{"id": "pg1", "title": "Composite study", "authors": ["Gao, Rui"], "year": 2025, "doi": "10.1000/g1", "fulltext_status": "ready", "chunk_count": 1}]
    chunks = {
        "pg1": [
            {
                "page_number": 7,
                "source_scope": "fulltext",
                "text": "The composite achieved a removal efficiency of 62.1% under identical testing conditions.",
            }
        ]
    }

    calls: list[str] = []

    def _naive_llm_judge(claim_text: str, evidence: list[dict[str, Any]]) -> dict[str, Any]:
        calls.append(claim_text)
        # Deliberately wrong LLM judgment trying to mark a numeric lie as supported
        return {
            "verdict": "supported",
            "confidence": 0.91,
            "rationale": "Looks similar.",
            "quote_index": 0,
        }

    # 1. With local_only=False: LLM is called, BUT deterministic numeric guard overrides to contradicted!
    report_hybrid = audit_paper_citations(
        tex, bib, papers, chunks, llm_judge_fn=_naive_llm_judge, local_only=False
    )
    assert len(calls) == 1
    assert report_hybrid["mode"] == "hybrid_llm"
    assert report_hybrid["privacy_blocked_llm"] is False
    assert report_hybrid["claims"][0]["verdict"] == "contradicted"
    assert any(m["type"] == "guard_override" for m in report_hybrid["claims"][0]["mismatch_details"])

    # 2. With local_only=True: LLM MUST NOT be called at all!
    calls.clear()
    report_local = audit_paper_citations(
        tex, bib, papers, chunks, llm_judge_fn=_naive_llm_judge, local_only=True
    )
    assert len(calls) == 0
    assert report_local["mode"] == "deterministic_local"
    assert report_local["privacy_blocked_llm"] is True
    assert report_local["claims"][0]["verdict"] == "contradicted"


@pytest.fixture
def citation_inputs():
    quote = "Quartz removal efficiency reached 96.4%."
    return (
        r"Quartz removal efficiency reached 96.4\% \cite{Quartz}.",
        "@article{Quartz, title={Quartz study}}",
        [{"id": "Quartz-id", "title": "Quartz study", "year": 2025}],
        {"Quartz-id": [{"source_scope": "fulltext", "text": quote, "page_number": 8}]},
    )


@pytest.mark.parametrize("failure", ["local_only", "corrupt", "missing", "masking"])
def test_privacy_failure_closes_callback(citation_inputs, monkeypatch, failure):
    cfg = config.load_config()
    if failure == "local_only":
        cfg.privacy.mode = "local_only"
        config.save_config(cfg)
    elif failure == "corrupt":
        config.CONFIG_PATH.write_text("{", encoding="utf-8")
    elif failure == "missing":
        config.CONFIG_PATH.unlink()
    else:
        def fail_mask(*args):
            raise ValueError("private-exception")
        monkeypatch.setattr(privacy.PrivacySession, "sanitize_text", fail_mask)
    report = audit_paper_citations(*citation_inputs, llm_judge_fn=lambda *_: pytest.fail("callback ran"))
    assert report["privacy_blocked_llm"] and report["mode"] == "deterministic_local"
    assert report["claims"][0]["verdict"] == "supported"
    assert "private-exception" not in str(report)


def test_callback_masks_all_fields_and_contains_errors(citation_inputs):
    cfg = config.load_config()
    cfg.privacy.custom_terms = [config.PrivacyTermRule(term=t) for t in ("Quartz", "2025")]
    config.save_config(cfg)
    calls = []
    def judge(claim, evidence):
        calls.append((claim, evidence))
        raise RuntimeError("private-exception")
    tex, bib, papers, chunks = citation_inputs
    tex = tex.replace("Quartz removal", r"Quartz /data/fixture/results.csv analyst@example.org removal")
    report = audit_paper_citations(tex, bib, papers, chunks, llm_judge_fn=judge)
    assert len(calls) == 1
    assert all(value not in str(calls) for value in ("Quartz", "2025", "analyst@example.org", "/data/fixture"))
    assert "private-exception" not in str(report)
    assert report["claims"][0]["evidence"][0]["bib_key"] == "Quartz"


@pytest.mark.parametrize("field,value", [
    ("verdict", []), ("verdict", "invalid"), ("confidence", True), ("confidence", "0.9"),
    ("confidence", float("nan")), ("confidence", 2), ("rationale", "  "), ("rationale", {}),
    ("quote_index", -1), ("quote_index", True), ("quote_index", 1), ("quote_index", None),
])
def test_invalid_judgment_keeps_local_result(citation_inputs, field, value):
    result = {"verdict": "contradicted", "confidence": 0.9, "rationale": "Remote", "quote_index": 0}
    if value is None:
        del result[field]
    else:
        result[field] = value
    report = audit_paper_citations(*citation_inputs, llm_judge_fn=lambda *_: result)
    assert report["claims"] == audit_paper_citations(*citation_inputs)["claims"]


def test_selected_quote_requires_own_numeric_support(citation_inputs):
    tex, bib, papers, chunks = citation_inputs
    chunks["Quartz-id"][0]["text"] = "Quartz removal efficiency was measured."
    result = {"verdict": "supported", "confidence": 1, "rationale": "Remote", "quote_index": 0}
    report = audit_paper_citations(tex, bib, papers, chunks, llm_judge_fn=lambda *_: result)
    assert report["claims"][0]["verdict"] == "partial"
    assert any(m["type"] == "guard_override" for m in report["claims"][0]["mismatch_details"])


def test_storage_fulltext_abstract_and_unknown_scope(citation_inputs):
    tex, bib, papers, chunks = citation_inputs
    project = storage.create_project("entailment")["id"]
    paper = storage.upsert_project_paper(project, papers[0])
    storage.replace_paper_chunks(project, paper["id"], chunks[paper["id"]])
    abstract = storage.upsert_project_paper(project, {"title": "Separate paper", "abstract": "Quartz removal efficiency reached 96.4%."})
    stored = storage.list_project_papers(project)
    rows = storage.list_paper_chunks(project, paper["id"])
    bib += "\n@article{abs, title={Separate paper}}"
    chunks = {paper["id"]: rows, abstract["id"]: [{**rows[0], "source_scope": "summary"}]}
    mixed = audit_paper_citations(tex.replace("{Quartz}", "{Quartz,abs,absent}"), bib, stored, chunks)["claims"][0]
    assert mixed["verdict"] == "partial"
    assert [(e["source_scope"], e["page_number"]) for e in mixed["evidence"]] == [("fulltext", 8), ("abstract", 0)]
    assert {m["bib_key"] for m in mixed["mismatch_details"]} == {"abs", "absent"}
    only = audit_paper_citations(tex.replace("{Quartz}", "{abs}"), bib, stored, chunks)["claims"][0]
    assert only["verdict"] == "unverified_no_fulltext"
    assert only["evidence"][0]["exact_quote"] == abstract["abstract"]


@pytest.mark.parametrize("target,other,verdict", [
    ("increased to 62%", "increased to 96%", "contradicted"),
    ("increased to 96%", "decreased to 62%", "supported"),
])
def test_directions_and_numbers_stay_with_entity(citation_inputs, target, other, verdict):
    _, bib, papers, chunks = citation_inputs
    claim = r"Sample A removal efficiency increased to 96\% \cite{Quartz}."
    quote = f"Sample B removal efficiency {other}, whereas Sample A removal efficiency {target}."
    chunks["Quartz-id"] = [
        {"source_scope": "fulltext", "page": 1, "text": f"Sample B removal efficiency {other}."},
        {"source_scope": "fulltext", "page": 9, "text": quote},
    ]
    result = audit_paper_citations(claim, bib, papers, chunks)["claims"][0]
    assert result["verdict"] == verdict
    assert (result["evidence"][0]["exact_quote"], result["evidence"][0]["page_number"]) == (quote, 9)


def test_analyte_qualifies_measurement_and_missing_evidence_limits_multi_cite(citation_inputs):
    _, bib, papers, _ = citation_inputs
    claim = r"Tetracycline removal efficiency increased to 96\% \cite{Quartz}."
    bib += "\n@article{other, title={Independent study}}"
    papers.append({"id": "other", "title": "Independent study"})
    wrong = "Rhodamine removal efficiency increased to 96%."
    right = "Tetracycline removal efficiency increased to 62%."
    chunks = {"Quartz-id": [{"text": right, "page": 4, "source_scope": "fulltext"},
                             {"text": wrong, "page": 7, "source_scope": "fulltext"}],
              "other": [{"text": wrong, "source_scope": "fulltext"}]}
    result = audit_paper_citations(claim, bib, papers, chunks)["claims"][0]
    assert result["verdict"] == "contradicted"
    assert (result["mismatch_details"][0]["quote"], result["mismatch_details"][0]["page_number"]) == (right, 4)
    mixed = claim.replace("96", "62").replace("{Quartz}", "{Quartz,other}")
    result = audit_paper_citations(mixed, bib, papers, chunks)["claims"][0]
    assert result["verdict"] == "partial"
    assert {"type": "no_matching_evidence", "bib_key": "other"} in result["mismatch_details"]


def test_valid_structured_judgment_applied(citation_inputs):
    response = {"verdict": "partial", "confidence": 0.75, "rationale": "Additional controls needed.", "quote_index": 0}
    result = audit_paper_citations(*citation_inputs, llm_judge_fn=lambda *_: response)["claims"][0]
    assert (result["verdict"], result["confidence"], result["rationale"]) == ("partial", 0.75, response["rationale"])
