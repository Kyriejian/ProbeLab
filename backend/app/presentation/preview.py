"""Fast DrawingML-to-SVG direct slide previewer for .pptx decks (no PowerPoint/LibreOffice required)."""
from __future__ import annotations

import base64
import html
import posixpath
import zipfile
from pathlib import Path
from typing import Any

import defusedxml.ElementTree as ET

P = "{http://schemas.openxmlformats.org/presentationml/2006/main}"
A = "{http://schemas.openxmlformats.org/drawingml/2006/main}"
R = "{http://schemas.openxmlformats.org/officeDocument/2006/relationships}"
PKG = "{http://schemas.openxmlformats.org/package/2006/relationships}"
EMU_PER_PX = 9525.0


def _emu(val: str | None, default: float = 0.0) -> float:
    try:
        return int(val or 0) / EMU_PER_PX
    except Exception:
        return default


def _rgb(node: Any, fallback: str = "#1e293b") -> str:
    if node is None:
        return fallback
    srgb = node.find(f".//{A}srgbClr")
    if srgb is not None and srgb.get("val"):
        return "#" + srgb.get("val")[:6]
    return fallback


def _resolve_rels(zf: zipfile.ZipFile, part_path: str) -> dict[str, str]:
    parent, name = posixpath.split(part_path)
    rel_path = f"{parent}/_rels/{name}.rels" if parent else f"_rels/{name}.rels"
    if rel_path not in zf.namelist():
        return {}
    root = ET.fromstring(zf.read(rel_path))
    out: dict[str, str] = {}
    for rel in root.findall(f"{PKG}Relationship"):
        rid = rel.get("Id")
        tgt = rel.get("Target")
        if rid and tgt:
            resolved = posixpath.normpath(posixpath.join(parent, tgt)) if not tgt.startswith("/") else tgt.lstrip("/")
            out[rid] = resolved
    return out


def render_pptx_preview(pptx_path: Path) -> dict[str, Any]:
    if not pptx_path.is_file():
        raise FileNotFoundError(f"PPTX not found: {pptx_path}")
    slides_out: list[dict[str, Any]] = []
    with zipfile.ZipFile(pptx_path) as zf:
        pres_root = ET.fromstring(zf.read("ppt/presentation.xml"))
        pres_rels = _resolve_rels(zf, "ppt/presentation.xml")
        sld_sz = pres_root.find(f"{P}sldSz")
        width = _emu(sld_sz.get("cx") if sld_sz is not None else None, 1280.0) or 1280.0
        height = _emu(sld_sz.get("cy") if sld_sz is not None else None, 720.0) or 720.0

        sld_ids = pres_root.findall(f"{P}sldIdLst/{P}sldId")
        for idx, sld_id in enumerate(sld_ids[:80], 1):
            rid = sld_id.get(f"{R}id")
            if not rid or rid not in pres_rels:
                continue
            slide_part = pres_rels[rid]
            if slide_part not in zf.namelist():
                continue
            s_root = ET.fromstring(zf.read(slide_part))
            s_rels = _resolve_rels(zf, slide_part)

            bg_node = s_root.find(f"{P}cSld/{P}bg")
            bg_color = _rgb(bg_node, "#f8fafc")
            svg_parts = [
                f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:.1f} {height:.1f}" width="{width:.1f}" height="{height:.1f}">',
                f'<rect x="0" y="0" width="{width:.1f}" height="{height:.1f}" fill="{bg_color}"/>',
            ]

            sp_tree = s_root.find(f"{P}cSld/{P}spTree")
            if sp_tree is not None:
                for elem in sp_tree:
                    tag = elem.tag
                    if tag == f"{P}sp":
                        xfrm = elem.find(f"{P}spPr/{A}xfrm")
                        if xfrm is None:
                            continue
                        off = xfrm.find(f"{A}off")
                        ext = xfrm.find(f"{A}ext")
                        if off is None or ext is None:
                            continue
                        x, y = _emu(off.get("x")), _emu(off.get("y"))
                        w, h = _emu(ext.get("cx")), _emu(ext.get("cy"))
                        sp_pr = elem.find(f"{P}spPr")
                        fill_el = sp_pr.find(f"{A}solidFill") if sp_pr is not None else None
                        ln_el = sp_pr.find(f"{A}ln/{A}solidFill") if sp_pr is not None else None
                        if fill_el is not None or ln_el is not None:
                            fill_c = _rgb(fill_el, "none") if fill_el is not None else "none"
                            stroke_c = _rgb(ln_el, "none") if ln_el is not None else "none"
                            svg_parts.append(
                                f'<rect x="{x:.1f}" y="{y:.1f}" width="{w:.1f}" height="{h:.1f}" rx="8" fill="{fill_c}" stroke="{stroke_c}" stroke-width="1.5"/>'
                            )
                        tx_body = elem.find(f"{P}txBody")
                        if tx_body is not None:
                            cy = y + 24
                            for para in tx_body.findall(f"{A}p"):
                                texts = [r.text or "" for r in para.findall(f".//{A}t")]
                                line = "".join(texts).strip()
                                if not line:
                                    cy += 12
                                    continue
                                rpr = para.find(f".//{A}rPr")
                                sz_pt = int(rpr.get("sz")) / 100.0 if (rpr is not None and rpr.get("sz")) else 16.0
                                px_size = max(11.0, min(64.0, sz_pt * 1.333))
                                txt_color = _rgb(rpr.find(f"{A}solidFill") if rpr is not None else None, "#0f172a")
                                bold = "bold" if (rpr is not None and rpr.get("b") == "1") else "normal"
                                # Basic line wrap inside box width
                                approx_chars = max(12, int(w / max(7.0, px_size * 0.62)))
                                wrapped = [line[i : i + approx_chars] for i in range(0, len(line), approx_chars)]
                                for wline in wrapped[:8]:
                                    esc = html.escape(wline)
                                    svg_parts.append(
                                        f'<text x="{x + 8:.1f}" y="{cy:.1f}" fill="{txt_color}" font-family="Inter, Calibri, sans-serif" font-size="{px_size:.1f}" font-weight="{bold}">{esc}</text>'
                                    )
                                    cy += px_size * 1.32
                                cy += 6
                    elif tag == f"{P}pic":
                        xfrm = elem.find(f"{P}spPr/{A}xfrm")
                        blip = elem.find(f".//{A}blip")
                        if xfrm is None or blip is None:
                            continue
                        off, ext = xfrm.find(f"{A}off"), xfrm.find(f"{A}ext")
                        emb = blip.get(f"{R}embed")
                        if off is None or ext is None or not emb or emb not in s_rels:
                            continue
                        img_part = s_rels[emb]
                        if img_part in zf.namelist():
                            raw_img = zf.read(img_part)
                            mime = "image/jpeg" if img_part.lower().endswith((".jpg", ".jpeg")) else "image/png"
                            b64 = base64.b64encode(raw_img).decode("ascii")
                            svg_parts.append(
                                f'<image x="{_emu(off.get("x")):.1f}" y="{_emu(off.get("y")):.1f}" width="{_emu(ext.get("cx")):.1f}" height="{_emu(ext.get("cy")):.1f}" href="data:{mime};base64,{b64}" preserveAspectRatio="xMidYMid meet"/>'
                            )
                    elif tag == f"{P}graphicFrame":
                        xfrm = elem.find(f"{P}xfrm")
                        tbl = elem.find(f".//{A}tbl")
                        if xfrm is None or tbl is None:
                            continue
                        off, ext = xfrm.find(f"{A}off"), xfrm.find(f"{A}ext")
                        if off is None or ext is None:
                            continue
                        tx, ty = _emu(off.get("x")), _emu(off.get("y"))
                        tw, th = _emu(ext.get("cx")), _emu(ext.get("cy"))
                        rows = tbl.findall(f"{A}tr")
                        if rows:
                            rh = th / max(1, len(rows))
                            for ri, row in enumerate(rows):
                                cells = row.findall(f"{A}tc")
                                cw = tw / max(1, len(cells))
                                for ci, cell in enumerate(cells):
                                    cx = tx + ci * cw
                                    cy = ty + ri * rh
                                    cfill = _rgb(cell.find(f"{A}tcPr/{A}solidFill"), "#1d4ed8" if ri == 0 else "#ffffff")
                                    ctext_c = "#ffffff" if ri == 0 else "#1e293b"
                                    svg_parts.append(
                                        f'<rect x="{cx:.1f}" y="{cy:.1f}" width="{cw:.1f}" height="{rh:.1f}" fill="{cfill}" stroke="#cbd5e1" stroke-width="1"/>'
                                    )
                                    val = "".join(t.text or "" for t in cell.findall(f".//{A}t")).strip()[:40]
                                    svg_parts.append(
                                        f'<text x="{cx + 8:.1f}" y="{cy + rh * 0.58:.1f}" fill="{ctext_c}" font-family="Inter, Calibri, sans-serif" font-size="13">{html.escape(val)}</text>'
                                    )

            svg_parts.append("</svg>")
            notes_text = ""
            for target in s_rels.values():
                if "notesSlides/" in target and target in zf.namelist():
                    try:
                        n_root = ET.fromstring(zf.read(target))
                        notes_text = " ".join(t.text or "" for t in n_root.findall(f".//{A}t")).strip()
                    except Exception:
                        pass
            slides_out.append({"index": idx, "svg": "".join(svg_parts), "notes": notes_text})

    return {"width": width, "height": height, "slide_count": len(slides_out), "slides": slides_out}
