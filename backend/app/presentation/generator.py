"""Structured 9-layout scientific PPTX generator using python-pptx."""
from __future__ import annotations

from pathlib import Path
from typing import Any

from pptx import Presentation
from pptx.dml.color import RGBColor
from pptx.enum.shapes import MSO_SHAPE
from pptx.enum.text import PP_ALIGN
from pptx.util import Inches, Pt

ALLOWED_LAYOUTS = {"cover", "section", "content", "flow", "comparison", "metrics", "table", "bar", "figure"}

THEMES: dict[str, dict[str, RGBColor]] = {
    "academic": {
        "bg": RGBColor(0xF8, 0xFA, 0xFC),
        "card": RGBColor(0xFF, 0xFF, 0xFF),
        "accent": RGBColor(0x1D, 0x4E, 0xD8),
        "accent2": RGBColor(0x0D, 0x94, 0x88),
        "title": RGBColor(0x0F, 0x17, 0x2A),
        "body": RGBColor(0x33, 0x41, 0x55),
        "muted": RGBColor(0x64, 0x74, 0x8B),
        "border": RGBColor(0xCB, 0xD5, 0xE1),
    },
    "dark": {
        "bg": RGBColor(0x0B, 0x11, 0x20),
        "card": RGBColor(0x16, 0x20, 0x33),
        "accent": RGBColor(0x38, 0xBD, 0xF8),
        "accent2": RGBColor(0x34, 0xD3, 0x99),
        "title": RGBColor(0xF8, 0xFA, 0xFC),
        "body": RGBColor(0xCB, 0xD5, 0xE1),
        "muted": RGBColor(0x94, 0xA3, 0xB8),
        "border": RGBColor(0x33, 0x41, 0x55),
    },
    "light": {
        "bg": RGBColor(0xFF, 0xFF, 0xFF),
        "card": RGBColor(0xF1, 0xF5, 0xF9),
        "accent": RGBColor(0x25, 0x63, 0xEB),
        "accent2": RGBColor(0x7C, 0x3A, 0xED),
        "title": RGBColor(0x11, 0x18, 0x27),
        "body": RGBColor(0x37, 0x41, 0x51),
        "muted": RGBColor(0x6B, 0x72, 0x80),
        "border": RGBColor(0xD1, 0xD5, 0xDB),
    },
}


def _set_bg(slide: Any, color: RGBColor) -> None:
    fill = slide.background.fill
    fill.solid()
    fill.fore_color.rgb = color


def _add_textbox(
    slide: Any,
    left: float,
    top: float,
    width: float,
    height: float,
    text: str,
    font_size: int,
    color: RGBColor,
    bold: bool = False,
    align: PP_ALIGN = PP_ALIGN.LEFT,
) -> Any:
    box = slide.shapes.add_textbox(Inches(left), Inches(top), Inches(width), Inches(height))
    tf = box.text_frame
    tf.word_wrap = True
    p = tf.paragraphs[0]
    p.alignment = align
    run = p.add_run()
    run.text = str(text or "")
    run.font.size = Pt(font_size)
    run.font.bold = bold
    run.font.color.rgb = color
    run.font.name = "Calibri"
    return box


def _add_card(slide: Any, left: float, top: float, width: float, height: float, fill_color: RGBColor, border_color: RGBColor) -> Any:
    shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(left), Inches(top), Inches(width), Inches(height))
    shape.fill.solid()
    shape.fill.fore_color.rgb = fill_color
    shape.line.color.rgb = border_color
    shape.line.width = Pt(1)
    return shape


def build_presentation(spec: dict[str, Any], output_path: Path, workspace_root: Path) -> dict[str, Any]:
    if not isinstance(spec, dict):
        raise ValueError("Presentation spec must be a JSON object.")
    slides_data = spec.get("slides")
    if not isinstance(slides_data, list) or not slides_data:
        raise ValueError("Presentation spec must contain a non-empty `slides` array.")
    if len(slides_data) > 60:
        raise ValueError("Maximum slide count is 60.")

    theme_name = str(spec.get("theme") or "academic").lower()
    palette = THEMES.get(theme_name, THEMES["academic"])
    prs = Presentation()
    prs.slide_width = Inches(13.333)
    prs.slide_height = Inches(7.5)
    blank = prs.slide_layouts[6]

    for idx, sdata in enumerate(slides_data, 1):
        layout = str(sdata.get("layout") or "content").lower()
        if layout not in ALLOWED_LAYOUTS:
            layout = "content"
        slide = prs.slides.add_slide(blank)
        _set_bg(slide, palette["bg"])

        title = str(sdata.get("title") or spec.get("deckTitle") or f"Slide {idx}")
        subtitle = str(sdata.get("subtitle") or "")
        footer = str(sdata.get("footer") or f"{spec.get('deckTitle', 'DeepLab Research')}  ·  {idx} / {len(slides_data)}")

        if layout == "cover":
            bar = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0), Inches(0), Inches(13.333), Inches(0.28))
            bar.fill.solid()
            bar.fill.fore_color.rgb = palette["accent"]
            bar.line.fill.background()
            _add_textbox(slide, 0.9, 2.0, 11.5, 1.8, title, 40, palette["title"], bold=True)
            if subtitle:
                _add_textbox(slide, 0.9, 3.8, 11.2, 1.2, subtitle, 20, palette["body"])
            meta = str(sdata.get("meta") or sdata.get("author") or "DeepLab Scientific Research Agent")
            _add_textbox(slide, 0.9, 5.6, 11.2, 0.6, meta, 14, palette["muted"])
        elif layout == "section":
            _add_textbox(slide, 1.0, 2.4, 11.3, 1.2, f"0{idx}" if idx < 10 else str(idx), 54, palette["accent"], bold=True)
            _add_textbox(slide, 1.0, 3.5, 11.3, 1.2, title, 34, palette["title"], bold=True)
            if subtitle:
                _add_textbox(slide, 1.0, 4.7, 10.8, 1.0, subtitle, 18, palette["body"])
        else:
            # Header bar
            _add_textbox(slide, 0.65, 0.42, 11.8, 0.72, title, 26, palette["title"], bold=True)
            if subtitle:
                _add_textbox(slide, 0.65, 1.08, 11.8, 0.45, subtitle, 14, palette["muted"])
            line = slide.shapes.add_shape(MSO_SHAPE.RECTANGLE, Inches(0.65), Inches(1.55), Inches(12.0), Inches(0.03))
            line.fill.solid()
            line.fill.fore_color.rgb = palette["accent"]
            line.line.fill.background()

            if layout == "content":
                bullets = sdata.get("bullets") or sdata.get("items") or []
                box = slide.shapes.add_textbox(Inches(0.8), Inches(1.85), Inches(11.6), Inches(4.8))
                tf = box.text_frame
                tf.word_wrap = True
                for b_idx, item in enumerate(bullets[:8]):
                    p = tf.paragraphs[0] if b_idx == 0 else tf.add_paragraph()
                    p.space_after = Pt(12)
                    run = p.add_run()
                    run.text = f"•  {item}"
                    run.font.size = Pt(18)
                    run.font.color.rgb = palette["body"]
                    run.font.name = "Calibri"

            elif layout == "metrics":
                items = (sdata.get("metrics") or sdata.get("items") or [])[:4]
                n = max(1, len(items))
                gap = 0.35
                card_w = (12.0 - gap * (n - 1)) / n
                for m_idx, item in enumerate(items):
                    left = 0.65 + m_idx * (card_w + gap)
                    _add_card(slide, left, 2.1, card_w, 3.8, palette["card"], palette["border"])
                    val = item.get("value", "") if isinstance(item, dict) else str(item)
                    lbl = item.get("label", "") if isinstance(item, dict) else ""
                    desc = item.get("detail", "") if isinstance(item, dict) else ""
                    _add_textbox(slide, left + 0.25, 2.45, card_w - 0.5, 1.1, str(val), 36, palette["accent"], bold=True, align=PP_ALIGN.CENTER)
                    _add_textbox(slide, left + 0.25, 3.7, card_w - 0.5, 0.7, str(lbl), 16, palette["title"], bold=True, align=PP_ALIGN.CENTER)
                    if desc:
                        _add_textbox(slide, left + 0.25, 4.45, card_w - 0.5, 1.1, str(desc), 13, palette["muted"], align=PP_ALIGN.CENTER)

            elif layout == "flow":
                steps = (sdata.get("steps") or sdata.get("items") or [])[:5]
                n = max(1, len(steps))
                gap = 0.3
                card_w = (12.0 - gap * (n - 1)) / n
                for f_idx, step in enumerate(steps):
                    left = 0.65 + f_idx * (card_w + gap)
                    _add_card(slide, left, 2.2, card_w, 3.6, palette["card"], palette["accent"])
                    lbl = step.get("label", f"Step {f_idx + 1}") if isinstance(step, dict) else f"Step {f_idx + 1}"
                    detail = step.get("detail", "") if isinstance(step, dict) else str(step)
                    _add_textbox(slide, left + 0.2, 2.4, card_w - 0.4, 0.6, str(lbl), 16, palette["accent"], bold=True)
                    _add_textbox(slide, left + 0.2, 3.1, card_w - 0.4, 2.4, str(detail), 14, palette["body"])

            elif layout == "comparison":
                left_col = sdata.get("left") or {"title": "Baseline", "bullets": []}
                right_col = sdata.get("right") or {"title": "Proposed", "bullets": []}
                for c_idx, col in enumerate((left_col, right_col)):
                    left = 0.65 + c_idx * 6.2
                    _add_card(slide, left, 1.9, 5.8, 4.7, palette["card"], palette["accent"] if c_idx == 1 else palette["border"])
                    _add_textbox(slide, left + 0.3, 2.15, 5.2, 0.6, str(col.get("title", "")), 20, palette["accent"] if c_idx == 1 else palette["title"], bold=True)
                    b_text = "\n".join(f"•  {b}" for b in (col.get("bullets") or [])[:6])
                    _add_textbox(slide, left + 0.3, 2.9, 5.2, 3.4, b_text, 15, palette["body"])

            elif layout == "table":
                columns = list(sdata.get("columns") or [])[:6]
                rows = list(sdata.get("rows") or [])[:8]
                if columns:
                    tshape = slide.shapes.add_table(len(rows) + 1, len(columns), Inches(0.65), Inches(1.95), Inches(12.0), Inches(4.5))
                    tbl = tshape.table
                    for ci, col in enumerate(columns):
                        cell = tbl.cell(0, ci)
                        cell.fill.solid()
                        cell.fill.fore_color.rgb = palette["accent"]
                        cell.text = str(col)
                        for p in cell.text_frame.paragraphs:
                            for r in p.runs:
                                r.font.bold = True
                                r.font.size = Pt(14)
                                r.font.color.rgb = RGBColor(0xFF, 0xFF, 0xFF)
                    for ri, row in enumerate(rows, 1):
                        for ci in range(len(columns)):
                            cell = tbl.cell(ri, ci)
                            cell.fill.solid()
                            cell.fill.fore_color.rgb = palette["card"]
                            cell.text = str(row[ci] if ci < len(row) else "")
                            for p in cell.text_frame.paragraphs:
                                for r in p.runs:
                                    r.font.size = Pt(13)
                                    r.font.color.rgb = palette["body"]

            elif layout == "bar":
                series = (sdata.get("series") or sdata.get("items") or [])[:6]
                max_val = max((float(x.get("value", 1)) for x in series if isinstance(x, dict)), default=1.0) or 1.0
                for bi, item in enumerate(series):
                    lbl = str(item.get("label", f"Item {bi + 1}")) if isinstance(item, dict) else str(item)
                    val = float(item.get("value", 0)) if isinstance(item, dict) else 0.0
                    top = 2.0 + bi * 0.78
                    _add_textbox(slide, 0.65, top, 2.8, 0.5, lbl, 14, palette["title"], bold=True)
                    bar_w = max(0.3, (val / max_val) * 7.6)
                    bar_shape = slide.shapes.add_shape(MSO_SHAPE.ROUNDED_RECTANGLE, Inches(3.6), Inches(top + 0.06), Inches(bar_w), Inches(0.42))
                    bar_shape.fill.solid()
                    bar_shape.fill.fore_color.rgb = palette["accent"] if bi % 2 == 0 else palette["accent2"]
                    bar_shape.line.fill.background()
                    unit = str(sdata.get("unit") or "")
                    _add_textbox(slide, 3.7 + bar_w, top, 1.6, 0.5, f"{val:g}{unit}", 14, palette["body"], bold=True)

            elif layout == "figure":
                img_rel = str(sdata.get("image") or "").strip()
                img_placed = False
                if img_rel:
                    cand = (workspace_root / img_rel).resolve()
                    try:
                        cand.relative_to(workspace_root.resolve())
                        if cand.is_file() and cand.suffix.lower() in {".png", ".jpg", ".jpeg"}:
                            slide.shapes.add_picture(str(cand), Inches(0.65), Inches(1.9), width=Inches(7.3))
                            img_placed = True
                    except Exception:
                        pass
                if not img_placed:
                    _add_card(slide, 0.65, 1.9, 7.3, 4.6, palette["card"], palette["border"])
                    _add_textbox(slide, 1.0, 3.8, 6.6, 0.8, sdata.get("caption") or "Figure Placeholder", 16, palette["muted"], align=PP_ALIGN.CENTER)
                bullets = (sdata.get("bullets") or [])[:4]
                if bullets:
                    _add_textbox(slide, 8.2, 1.95, 4.4, 4.5, "\n\n".join(f"•  {b}" for b in bullets), 15, palette["body"])

            _add_textbox(slide, 0.65, 6.95, 12.0, 0.35, footer, 11, palette["muted"])

        notes = str(sdata.get("notes") or "").strip()
        if notes:
            slide.notes_slide.notes_text_frame.text = notes

    output_path.parent.mkdir(parents=True, exist_ok=True)
    prs.save(str(output_path))
    rel = output_path.resolve().relative_to(workspace_root.resolve()).as_posix()
    return {"path": rel, "slide_count": len(slides_data), "theme": theme_name}
