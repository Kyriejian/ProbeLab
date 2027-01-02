"""Publication-grade SVG + 300 DPI PNG figure engine (pure numpy + Pillow).

Track 5A. Renders Nature/ACS/Science/RSC-style figures from a small scene graph,
serialized to (a) legal SVG with precise inward ticks, sub/superscript labels and
colourblind-safe palettes, and (b) a real 300 DPI PNG via a minimal Pillow
rasterizer (no Cairo / matplotlib required).

Design principle: build once as a *scene* (list of draw commands in mm), then
serialize twice. This keeps the vector and raster outputs consistent and avoids
any dependence on a system SVG renderer.
"""
from __future__ import annotations

import base64
from collections import OrderedDict
import csv
import io
import json
import math
from typing import Any, Dict, List, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

__all__ = [
    "PRESETS", "PALETTES",
    "render_publication_figure", "render_png_preview_bytes",
    "build_paper_figure_bundle", "_validate_figure_spec",
]

# --------------------------------------------------------------------------- #
# Style constants                                                              #
# --------------------------------------------------------------------------- #

# Journal figure sizes in millimetres (width, height).
PRESETS: Dict[str, Tuple[float, float]] = {
    "nature_single": (89.0, 68.0),
    "nature_double": (183.0, 110.0),
    "acs_single": (84.0, 64.0),
    "acs_double": (178.0, 105.0),
    "science_single": (55.0, 50.0),
    "rsc_single": (83.0, 64.0),
}

# Colourblind-safe academic palettes.
PALETTES: Dict[str, List[str]] = {
    "okabe_ito": ["#0072B2", "#E69F00", "#009E73", "#D55E00", "#CC79A7",
                  "#56B4E9", "#F0E442", "#000000"],
    "tol_muted": ["#332288", "#88CCEE", "#44AA99", "#117733", "#999933",
                  "#DDCC77", "#CC6677", "#882255"],
    "nature_npg": ["#E64B35", "#4DBBD5", "#00A087", "#3C5488", "#F39B7F",
                   "#8491B4", "#91D1C2", "#7E6148"],
    "graphite_mono": ["#1a1a1a", "#4d4d4d", "#808080", "#b3b3b3", "#666666",
                      "#999999", "#333333", "#cccccc"],
}

_INK = "#000000"
_AXIS_GRAY = "#333333"
_ERR_GRAY = "#444444"


# --------------------------------------------------------------------------- #
# Small utilities                                                              #
# --------------------------------------------------------------------------- #

def _xml_escape(s: Any) -> str:
    if any(ord(c) < 32 and c not in '\t\n\r' or ord(c) in (0xFFFE, 0xFFFF) for c in str(s)):
        raise ValueError('invalid XML text character')
    return (str(s).replace("&", "&amp;").replace("<", "&lt;")
            .replace(">", "&gt;").replace('"', "&quot;").replace("'", "&apos;"))


def _fmt_num(v: float, sig: int = 3) -> str:
    if not math.isfinite(v):
        raise ValueError("non-finite figure annotation")
    av = abs(v)
    if av == 0.0:
        return "0"
    if av >= 1e4 or av < 1e-3:
        return f"{v:.{max(sig - 1, 1)}e}"
    return f"{v:.{sig}g}"


def _nice_ticks(lo: float, hi: float, n: int = 5) -> List[float]:
    if not (math.isfinite(lo) and math.isfinite(hi)):
        raise ValueError("Axis limits must be finite")
    if hi <= lo:
        return [lo]
    span = hi - lo
    if not math.isfinite(span) or span <= 0.0:
        raise ValueError("Axis span overflows finite limits")
    step0 = span / max(n, 1)
    mag = 10.0 ** math.floor(math.log10(step0))
    step = 1.0
    for m in (1.0, 2.0, 5.0, 10.0):
        step = m * mag
        if step0 <= step * 1.05:
            break
    start = math.ceil(lo / step - 1e-12) * step
    ticks: List[float] = []
    for i in range(n + 3):
        v = start + i * step
        if v > hi + step * 1e-9:
            break
        if abs(v) < step * 1e-10:
            v = 0.0
        if v >= lo - step * 1e-9:
            ticks.append(v)
    return ticks


_LATIN_FONT_CANDIDATES = (
    "arial.ttf",
    "segoeui.ttf",
    "DejaVuSans.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)

_SYMBOL_FONT_CANDIDATES = (
    "segoeui.ttf",
    "DejaVuSans.ttf",
    "seguisym.ttf",
    "cambria.ttc",
    "calibri.ttf",
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
)

_CJK_FONT_CANDIDATES = (
    "msyh.ttc",
    "C:/Windows/Fonts/msyh.ttc",
    "simhei.ttf",
    "C:/Windows/Fonts/simhei.ttf",
    "simsun.ttc",
    "C:/Windows/Fonts/simsun.ttc",
    "/System/Library/Fonts/PingFang.ttc",
    "PingFang.ttc",
    "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
    "/usr/share/fonts/noto-cjk/NotoSansCJK-Regular.ttc",
    "NotoSansCJK-Regular.ttc",
)

_UNICODE_SUP_MAP: Dict[str, str] = {
    "\u2070": "0", "\u00b9": "1", "\u00b2": "2", "\u00b3": "3",
    "\u2074": "4", "\u2075": "5", "\u2076": "6", "\u2077": "7",
    "\u2078": "8", "\u2079": "9", "\u207a": "+", "\u207b": "-",
    "\u207c": "=", "\u207d": "(", "\u207e": ")", "\u2071": "i",
    "\u207f": "n",
}

_UNICODE_SUB_MAP: Dict[str, str] = {
    "\u2080": "0", "\u2081": "1", "\u2082": "2", "\u2083": "3",
    "\u2084": "4", "\u2085": "5", "\u2086": "6", "\u2087": "7",
    "\u2088": "8", "\u2089": "9", "\u208a": "+", "\u208b": "-",
    "\u208c": "=", "\u208d": "(", "\u208e": ")", "\u2090": "a",
    "\u2091": "e", "\u2092": "o", "\u2093": "x", "\u2095": "h",
    "\u2096": "k", "\u2097": "l", "\u2098": "m", "\u2099": "n",
    "\u209a": "p", "\u209b": "s", "\u209c": "t",
}


def _has_cjk(text: str) -> bool:
    for ch in text:
        code = ord(ch)
        if 0x2E80 <= code <= 0x9FFF or 0xF900 <= code <= 0xFAFF or 0xFF00 <= code <= 0xFFEF:
            return True
    return False


def _load_first_font(candidates: Tuple[str, ...], size: int):
    for p in candidates:
        try:
            return ImageFont.truetype(p, size)
        except Exception:
            continue
    return None


def _load_font(size: int, *, prefer_cjk: bool = False):
    candidates = (
        (*_CJK_FONT_CANDIDATES, *_LATIN_FONT_CANDIDATES)
        if prefer_cjk
        else (*_LATIN_FONT_CANDIDATES, *_CJK_FONT_CANDIDATES)
    )
    loaded = _load_first_font(candidates, size)
    if loaded is not None:
        return loaded
    try:
        return ImageFont.load_default(size=size)
    except Exception:  # pragma: no cover
        return ImageFont.load_default()


MAX_LABEL_LEN = 500
_FONT_CACHE_MAX = 256
_GLYPH_CACHE_MAX = 4096
_NOTDEF_CACHE_MAX = 256

_FONT_CACHE: OrderedDict[Tuple[int, str], Any] = OrderedDict()
_GLYPH_CACHE: OrderedDict[Tuple[str, str], bool] = OrderedDict()
_NOTDEF_CACHE: OrderedDict[Tuple[str, int], Tuple[Tuple[int, int], bytes]] = OrderedDict()


def _lru_get(cache: OrderedDict, key: Any) -> Any:
    if key in cache:
        cache.move_to_end(key)
        return cache[key]
    return None


def _lru_set(cache: OrderedDict, key: Any, value: Any, maxsize: int) -> None:
    cache[key] = value
    cache.move_to_end(key)
    while len(cache) > maxsize:
        cache.popitem(last=False)


def _font_path_key(font: Any) -> str:
    path = getattr(font, "path", None)
    index = getattr(font, "index", 0)
    if path:
        return f"{path}#{index}"
    return f"{type(font).__name__}#{index}"


def _font(size: int, *, cjk: bool = False, family: str | None = None):
    role = family if family is not None else ("cjk" if cjk else "latin")
    sz = max(int(round(size)), 6)
    key = (sz, role)
    cached = _lru_get(_FONT_CACHE, key)
    if cached is not None:
        return cached
    if role == "symbol":
        f = _load_first_font(_SYMBOL_FONT_CANDIDATES, sz)
        if f is None:
            f = _load_font(sz, prefer_cjk=False)
    elif role == "cjk":
        f = _load_font(sz, prefer_cjk=True)
    else:
        f = _load_font(sz, prefer_cjk=False)
    _lru_set(_FONT_CACHE, key, f, _FONT_CACHE_MAX)
    return f


def _font_candidates_for_size(size: int, role: str) -> List[Any]:
    """Return ordered distinct font objects for a given role without duplicates."""
    sz = max(int(round(size)), 6)
    cache_key = (sz, f"list:{role}")
    cached = _lru_get(_FONT_CACHE, cache_key)
    if cached is not None:
        return cached
    if role == "symbol":
        cands = _SYMBOL_FONT_CANDIDATES
    elif role == "cjk":
        cands = _CJK_FONT_CANDIDATES
    else:
        cands = _LATIN_FONT_CANDIDATES
    out: List[Any] = []
    seen_paths: set[str] = set()
    for path in cands:
        try:
            f = ImageFont.truetype(path, sz)
            ident = str(getattr(f, "path", path))
            if ident not in seen_paths:
                seen_paths.add(ident)
                out.append(f)
        except Exception:
            continue
    if not out:
        out.append(_font(sz, family=role))
    _lru_set(_FONT_CACHE, cache_key, out, _FONT_CACHE_MAX)
    return out


def _notdef_signature(font) -> Tuple[Tuple[int, int], bytes]:
    fkey = (_font_path_key(font), int(getattr(font, "size", 0) or 0))
    cached = _lru_get(_NOTDEF_CACHE, fkey)
    if cached is not None:
        return cached
    try:
        m = font.getmask("\ufffe")
        sig = (tuple(m.size), bytes(m))
    except Exception:
        sig = ((0, 0), b"")
    _lru_set(_NOTDEF_CACHE, fkey, sig, _NOTDEF_CACHE_MAX)
    return sig


def _font_has_glyph(font, ch: str) -> bool:
    """Detect whether `font` has a genuine glyph for `ch` (not .notdef tofu box)."""
    if not ch or ch.isspace():
        return True
    key = (_font_path_key(font), ch)
    cached = _lru_get(_GLYPH_CACHE, key)
    if cached is not None:
        return cached
    try:
        mask = font.getmask(ch)
        sig = (tuple(mask.size), bytes(mask))
        notdef_sig = _notdef_signature(font)
        has_it = sig[0][0] > 0 and sig[0][1] > 0 and sig != notdef_sig
        if has_it and notdef_sig[0] == (0, 0):
            # Fallback check against a known unassigned codepoint when \ufffe is empty
            m2 = font.getmask("\u0378")
            sig2 = (tuple(m2.size), bytes(m2))
            if sig2[0][0] > 0 and sig == sig2:
                has_it = False
    except Exception:
        has_it = False
    _lru_set(_GLYPH_CACHE, key, has_it, _GLYPH_CACHE_MAX)
    return has_it


def _segment_by_font(txt: str, size_px: float) -> List[Tuple[str, Any, str]]:
    """Split text into contiguous `(chunk, font, script_mode)` runs with zero tofu boxes.

    `script_mode` is one of `"normal"`, `"sup"`, or `"sub"`. When no system symbol font
    contains a Unicode superscript/subscript glyph (e.g. `\u207b` or `\u2082`), it is
    decomposed into an ASCII character rendered with micro-offset superscript/subscript.
    """
    if not txt:
        return []
    if len(txt) > MAX_LABEL_LEN:
        txt = txt[:MAX_LABEL_LEN]
    sz = max(int(round(size_px)), 6)
    sub_sz = max(int(round(size_px * 0.7)), 6)
    latin_fonts = _font_candidates_for_size(sz, "latin")
    symbol_fonts = _font_candidates_for_size(sz, "symbol")
    cjk_fonts = _font_candidates_for_size(sz, "cjk")
    sub_latin = _font(sub_sz, family="latin")

    segments: List[Tuple[str, Any, str]] = []
    for ch in txt:
        chosen_font = None
        chosen_char = ch
        chosen_mode = "normal"

        if ch.isspace():
            chosen_font = segments[-1][1] if segments and segments[-1][2] == "normal" else latin_fonts[0]
        elif _has_cjk(ch):
            for f in (*cjk_fonts, *symbol_fonts, *latin_fonts):
                if _font_has_glyph(f, ch):
                    chosen_font = f
                    break
        elif ord(ch) < 128:
            for f in (*latin_fonts, *symbol_fonts, *cjk_fonts):
                if _font_has_glyph(f, ch):
                    chosen_font = f
                    break
        else:
            # Non-ASCII symbols, Greek letters, Unicode superscripts/subscripts
            for f in (*symbol_fonts, *latin_fonts, *cjk_fonts):
                if _font_has_glyph(f, ch):
                    chosen_font = f
                    break
            if chosen_font is None:
                if ch in _UNICODE_SUP_MAP:
                    chosen_char = _UNICODE_SUP_MAP[ch]
                    chosen_font = sub_latin
                    chosen_mode = "sup"
                elif ch in _UNICODE_SUB_MAP:
                    chosen_char = _UNICODE_SUB_MAP[ch]
                    chosen_font = sub_latin
                    chosen_mode = "sub"

        if chosen_font is None:
            chosen_font = cjk_fonts[0] if _has_cjk(ch) else latin_fonts[0]

        if segments and segments[-1][1] is chosen_font and segments[-1][2] == chosen_mode:
            prev_txt, prev_font, prev_mode = segments[-1]
            segments[-1] = (prev_txt + chosen_char, prev_font, prev_mode)
        else:
            segments.append((chosen_char, chosen_font, chosen_mode))

    return segments


def _axis_mappers(xmin, xmax, ymin, ymax, x0, y0, w, h):
    def fx(v):
        return x0 + (v - xmin) / (xmax - xmin) * w

    def fy(v):
        return y0 + h - (v - ymin) / (ymax - ymin) * h
    return fx, fy


_MM_PER_PT = 25.4 / 72


# --------------------------------------------------------------------------- #
# Scene primitives (coordinates in mm, y grows downward)                       #
# --------------------------------------------------------------------------- #

def _run(t: str, sub: bool = False, sup: bool = False):
    return (t, sub, sup)


def _rect(x, y, w, h, fill=None, stroke=None, sw=0.25):
    return {"type": "rect", "x": x, "y": y, "w": w, "h": h,
            "fill": fill, "stroke": stroke, "sw": sw}


def _line(x1, y1, x2, y2, stroke=_INK, sw=0.3, dash=None):
    return {"type": "line", "x1": x1, "y1": y1, "x2": x2, "y2": y2,
            "stroke": stroke, "sw": sw, "dash": dash}


def _polyline(points, fill=None, stroke=_INK, sw=0.3, closed=False):
    return {"type": "polyline", "points": points, "fill": fill,
            "stroke": stroke, "sw": sw, "closed": closed}


def _polygon(points, fill, stroke=None, sw=0.25):
    return {"type": "polyline", "points": points, "fill": fill,
            "stroke": stroke, "sw": sw, "closed": True, "alpha": 0.22}


def _circle(cx, cy, r, fill=None, stroke=_INK, sw=0.3):
    return {"type": "circle", "cx": cx, "cy": cy, "r": r,
            "fill": fill, "stroke": stroke, "sw": sw}


def _text(x, y, runs, size=6.5, anchor="start", fill=_INK):
    if isinstance(runs, str):
        runs = [(runs, False, False)]
    return {"type": "text", "x": x, "y": y, "runs": runs,
            "size": size * _MM_PER_PT, "anchor": anchor, "fill": fill}


# --------------------------------------------------------------------------- #
# Scene -> SVG                                                                 #
# --------------------------------------------------------------------------- #

def _svg_attr(d: Dict[str, Any]) -> str:
    parts = []
    for k, v in d.items():
        if v is None:
            continue
        parts.append(f'{k}="{_xml_escape(v)}"')
    return " ".join(parts)


def _scene_to_svg(scene: List[Dict[str, Any]], w_mm: float, h_mm: float) -> str:
    out: List[str] = []
    out.append(f'<svg xmlns="http://www.w3.org/2000/svg" width="{w_mm}mm" '
               f'height="{h_mm}mm" viewBox="0 0 {w_mm} {h_mm}">')
    out.append(f'<rect x="0" y="0" width="{w_mm}" height="{h_mm}" '
               f'fill="#ffffff"/>')
    for item in scene:
        t = item["type"]
        if t == "rect":
            d = {"x": item["x"], "y": item["y"], "width": item["w"],
                 "height": item["h"]}
            if item["fill"]:
                d["fill"] = item["fill"]
            else:
                d["fill"] = "none"
            if item["stroke"]:
                d["stroke"] = item["stroke"]
                d["stroke-width"] = item["sw"]
            out.append(f'<rect {_svg_attr(d)}/>')
        elif t == "line":
            d = {"x1": item["x1"], "y1": item["y1"], "x2": item["x2"],
                 "y2": item["y2"], "stroke": item["stroke"],
                 "stroke-width": item["sw"]}
            if item["dash"]:
                d["stroke-dasharray"] = item["dash"]
            out.append(f'<line {_svg_attr(d)}/>')
        elif t == "polyline":
            pts = " ".join(f"{px:.4f},{py:.4f}" for px, py in item["points"])
            d = {"points": pts, "fill": item["fill"] or "none",
                 "stroke": item["stroke"] or "none", "stroke-width": item["sw"]}
            if "alpha" in item:
                d["fill-opacity"] = item["alpha"]
            out.append(f'<polyline {_svg_attr(d)}/>')
        elif t == "circle":
            d = {"cx": item["cx"], "cy": item["cy"], "r": item["r"],
                 "fill": item["fill"] or "none", "stroke": item["stroke"] or "none",
                 "stroke-width": item["sw"]}
            out.append(f'<circle {_svg_attr(d)}/>')
        elif t == "text":
            size = item["size"]
            anchor = {"start": "start", "middle": "middle", "end": "end"}.get(
                item["anchor"], "start")
            spans: List[str] = []
            for txt, sub, sup in item["runs"]:
                if sub:
                    spans.append(f'<tspan baseline-shift="sub" '
                                 f'font-size="{size * 0.7:.2f}">{_xml_escape(txt)}</tspan>')
                elif sup:
                    spans.append(f'<tspan baseline-shift="super" '
                                 f'font-size="{size * 0.7:.2f}">{_xml_escape(txt)}</tspan>')
                else:
                    spans.append(_xml_escape(txt))
            d = {"x": item["x"], "y": item["y"],
                 "font-family": "Arial, 'Segoe UI', 'PingFang SC', 'Microsoft YaHei', 'Noto Sans CJK SC', sans-serif",
                 "font-size": size, "fill": item["fill"], "text-anchor": anchor}
            out.append(f'<text {_svg_attr(d)}>{"".join(spans)}</text>')
    out.append("</svg>")
    return "\n".join(out)


# --------------------------------------------------------------------------- #
# Scene -> PNG (minimal Pillow rasterizer)                                     #
# --------------------------------------------------------------------------- #

def _text_runs_width(runs, size):
    w = 0.0
    for txt, sub, sup in runs:
        fs = size * (0.7 if (sub or sup) else 1.0)
        for seg_txt, seg_font, seg_mode in _segment_by_font(str(txt), fs):
            try:
                w += seg_font.getlength(seg_txt)
            except Exception:
                eff = fs * (0.7 if seg_mode in ("sup", "sub") else 1.0)
                w += len(seg_txt) * eff * 0.55
    return w


def _draw_text(draw, x, y, runs, size, fill, anchor, scale):
    anchor = anchor or "start"
    size_px = size * scale
    total = _text_runs_width(runs, size_px)
    if anchor == "middle":
        cx = x - total / 2.0
    elif anchor == "end":
        cx = x - total
    else:
        cx = x
    cursor = cx
    for txt, sub, sup in runs:
        fs = size_px * (0.7 if (sub or sup) else 1.0)
        base_dy = size_px * 0.28 if sub else (-size_px * 0.28 if sup else 0.0)
        for seg_txt, seg_font, seg_mode in _segment_by_font(str(txt), fs):
            if seg_mode == "sup":
                dy = base_dy - fs * 0.28
            elif seg_mode == "sub":
                dy = base_dy + fs * 0.28
            else:
                dy = base_dy
            draw.text((cursor, y + dy), seg_txt, font=seg_font, fill=fill, anchor="ls")
            try:
                cursor += seg_font.getlength(seg_txt)
            except Exception:
                eff = fs * (0.7 if seg_mode in ("sup", "sub") else 1.0)
                cursor += len(seg_txt) * eff * 0.55


def _scene_to_png(scene, w_mm, h_mm, dpi) -> bytes:
    scale = dpi / 25.4
    w_px = int(round(w_mm * scale))
    h_px = int(round(h_mm * scale))
    img = Image.new("RGB", (w_px, h_px), (255, 255, 255))
    draw = ImageDraw.Draw(img, "RGBA")

    def _c(color, alpha=255):
        if color is None:
            return None
        c = color.lstrip("#")
        r = int(c[0:2], 16)
        g = int(c[2:4], 16)
        b = int(c[4:6], 16)
        return (r, g, b, alpha)

    for item in scene:
        t = item["type"]
        if t == "rect":
            box = [item["x"] * scale, item["y"] * scale,
                   (item["x"] + item["w"]) * scale, (item["y"] + item["h"]) * scale]
            fill = _c(item["fill"]) if item["fill"] else None
            outline = _c(item["stroke"]) if item["stroke"] else None
            draw.rectangle(box, fill=fill, outline=outline,
                           width=max(1, int(item["sw"] * scale)))
        elif t == "line":
            p0 = (item["x1"] * scale, item["y1"] * scale)
            p1 = (item["x2"] * scale, item["y2"] * scale)
            width = max(1, round(item["sw"] * scale))
            if item["dash"]:  # Vertical peak guides
                on, off = (float(v) * scale for v in item["dash"].split(","))
                top, bottom = sorted((p0[1], p1[1]))
                for y in np.arange(top, bottom, on + off):
                    draw.line([(p0[0], y), (p0[0], min(y + on, bottom))],
                              fill=_c(item["stroke"]), width=width)
            else:
                draw.line([p0, p1], fill=_c(item["stroke"]), width=width)
        elif t == "polyline":
            pts = [(px * scale, py * scale) for px, py in item["points"]]
            if item["closed"] and item["fill"]:
                draw.polygon(pts, fill=_c(item["fill"], round(255 * item.get("alpha", 1))))
            elif len(pts) >= 2:
                draw.line(pts, fill=_c(item["stroke"]),
                          width=max(1, int(item["sw"] * scale)))
        elif t == "circle":
            r = item["r"] * scale
            cx, cy = item["cx"] * scale, item["cy"] * scale
            fill = _c(item["fill"]) if item["fill"] else None
            outline = _c(item["stroke"]) if item["stroke"] else None
            draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=fill, outline=outline,
                         width=max(1, int(item["sw"] * scale)))
        elif t == "text":
            _draw_text(draw, item["x"] * scale, item["y"] * scale, item["runs"],
                       item["size"], _c(item["fill"]), item["anchor"], scale)
    buf = io.BytesIO()
    img.save(buf, format="PNG", dpi=(dpi, dpi))
    return buf.getvalue()


# --------------------------------------------------------------------------- #
# Axes helper                                                                  #
# --------------------------------------------------------------------------- #

def _width(runs, size):
    if isinstance(runs, str):
        runs = [_run(runs)]
    return _text_runs_width(runs, 100) * size * _MM_PER_PT / 100


def _label(scene, x, y, text, room, size=6.5, anchor="middle"):
    width = _width(text, size)
    if width > room:
        size *= room / width
    scene.append(_text(x, y, text, size, anchor))


def _axes(scene, spec, xs, ys, *, categories=None, headers=(), square=False, brackets=0):
    width, height = spec["_size"]
    left = min(14, width * 0.28)
    right = min(5, width * 0.1)
    w = width - left - right
    title_offset = float(spec.get("_title_offset") or 0.0)
    top = (4.5 if spec.get("_panel") else 1.5) + title_offset
    if spec.get("y_label"):
        _label(scene, left, top + 2, spec["y_label"], w, 7, "start")
        top += 3.6
    # Pack legends, parameter labels and peak positions above the data area.
    cursor = left
    for text, color in headers:
        key = 4 if color else 0
        space = min(w, _width(text, 6) + key + 1)
        if cursor > left and cursor + space > left + w:
            cursor = left
            top += 3.2
        if color:
            scene.append(_line(cursor, top + 1.2, cursor + 3, top + 1.2, color, 0.45))
        _label(scene, cursor + key, top + 2, text, space - key, 6, "start")
        cursor += space + 1
    if headers:
        top += 3.4
    top += 1.5
    h = height - top - (9 if spec.get("x_label") else 5)
    if h < 5 or w < 6:
        raise ValueError("Labels exceed panel space; choose a larger preset")
    if square:
        side = min(w, h)
        left += (w - side) / 2
        w = h = side

    def limits(arrays):
        low, high = min(float(np.min(a)) for a in arrays), max(float(np.max(a)) for a in arrays)
        span = high - low
        if not (math.isfinite(low) and math.isfinite(high) and math.isfinite(span)):
            raise ValueError("Data range overflows finite floating-point limits")
        pad = (span or abs(high) or 1.0) * 0.09
        lo_out, hi_out = low - pad, high + pad
        if not (math.isfinite(lo_out) and math.isfinite(hi_out) and math.isfinite(hi_out - lo_out)):
            raise ValueError("Padded axis limits overflow finite floating-point limits")
        return lo_out, hi_out

    if square:
        xmin, xmax = ymin, ymax = limits([*xs, *ys, [0]])
    else:
        xmin, xmax = (-0.5, len(categories) - 0.5) if categories else limits(xs)
        ymin, ymax = limits(ys)
    if brackets:
        reserve = 4.3 * brackets
        if reserve > h - 5:
            raise ValueError("Too many significance brackets for panel height")
        ymax += (ymax - ymin) * reserve / (h - reserve)
        if not (math.isfinite(ymax) and math.isfinite(ymax - ymin)):
            raise ValueError("Axis limits overflow finite floating-point limits")
    fx, fy = _axis_mappers(xmin, xmax, ymin, ymax, left, top, w, h)
    bottom = top + h
    scene.extend([_line(left, bottom, left + w, bottom, _AXIS_GRAY, 0.3),
                  _line(left, top, left, bottom, _AXIS_GRAY, 0.3)])
    xt = list(range(len(categories))) if categories else _nice_ticks(xmin, xmax, min(5, max(2, int(w / 10))))
    yt = _nice_ticks(ymin, ymax, min(5, max(2, int(h / 5))))
    def ticks(values):
        for digits in range(3, 18):
            labels = [_fmt_num(v, digits) for v in values]
            if len(set(labels)) == len(values):
                return labels
        return labels
    for v, text in zip(xt, categories or ticks(xt)):
        px = fx(v)
        scene.append(_line(px, bottom, px, bottom - 1.2, _AXIS_GRAY, 0.25))
        step = fx(xt[1]) - fx(xt[0]) if len(xt) > 1 else w
        _label(scene, px, bottom + 3, text, min(step * 0.9, 2 * (width - px - 0.4)), 6)
    for v, text in zip(yt, ticks(yt)):
        py = fy(v)
        scene.append(_line(left, py, left + 1.2, py, _AXIS_GRAY, 0.25))
        _label(scene, left - 1, py + 0.75, text, left - 1.5, 6, "end")
    if spec.get("x_label"):
        _label(scene, left + w / 2, bottom + 7, spec["x_label"], w, 7)
    return fx, fy, top


def _errorbar(scene, x, low, high, cap=0.8):
    scene.append(_line(x, low, x, high, _ERR_GRAY, 0.25))
    for y in (low, high):
        scene.append(_line(x - cap, y, x + cap, y, _ERR_GRAY, 0.25))


def _array(values, length=None):
    a = np.asarray(values, dtype=float)
    if a.ndim != 1 or not a.size or not np.isfinite(a).all():
        raise ValueError("Expected a non-empty finite numeric vector")
    if length is not None and len(a) != length:
        raise ValueError("Mismatched vector lengths")
    return a


def _sig_symbol(p):
    return "***" if p < 0.001 else "**" if p < 0.01 else "*" if p < 0.05 else "ns"


def _build_group_comparison(scene, spec, palette):
    data = spec["data"]
    groups = data["groups"]
    labels = [str(g.get("label", f"G{i}")) for i, g in enumerate(groups)]
    vals = [_array(g["values"]) for g in groups]
    means = [float(g.mean()) for g in vals]
    errors = []
    kind = str(data.get("error", "sd")).lower()
    if not groups or kind not in ('sd','sem','ci95','none'):
        raise ValueError('provide groups and an error type of sd, sem, ci95 or none')
    for g in vals:
        e = float(g.std(ddof=1)) if len(g) > 1 and kind != "none" else 0.0
        if kind in ("sem", "ci95"):
            e /= math.sqrt(len(g))
            if kind == "ci95" and e:
                from .stats_engine import t_ppf
                e *= t_ppf(0.975, len(g) - 1)
        errors.append(e)
    annotations = data.get("stat_annotations", [])
    extent = [0] + [m + sign * e for m, e in zip(means, errors) for sign in (-1, 1)]
    fx, fy, top = _axes(scene, spec, [], [*vals, extent], categories=labels, brackets=len(annotations))
    if min(extent) < 0 or any(min(g) < 0 for g in vals):
        scene.append(_line(fx(-0.5), fy(0), fx(len(vals) - 0.5), fy(0), _AXIS_GRAY, 0.2))
    for i, (g, m, e) in enumerate(zip(vals, means, errors)):
        center, bar = fx(i), fx(0.55) - fx(0)
        scene.append(_rect(center - bar / 2, min(fy(m), fy(0)), bar, abs(fy(0) - fy(m)),
                           fill=palette[i % len(palette)], stroke=_INK, sw=0.2))
        if e:
            _errorbar(scene, center, fy(m - e), fy(m + e), min(1.5, bar / 4))
        offsets = np.random.default_rng(42 + i).permutation(np.linspace(-0.21, 0.21, len(g)))
        for v, offset in zip(g, offsets):
            scene.append(_circle(fx(i + (offset if len(g) > 1 else 0)), fy(v), 0.44, fill=_INK, stroke=None))
    for level, ann in enumerate(annotations):
        i, j = (labels.index(k) if isinstance(k, str) and k in labels else int(k) for k in ann["pair"])
        if not ann.get('label') and ('p' not in ann or not 0 <= float(ann['p']) <= 1):
            raise ValueError('each comparison needs an explicit p-value or label')
        if i == j or not 0 <= min(i, j) <= max(i, j) < len(groups):
            raise ValueError("Unknown group in stat_annotations")
        y = top + 2.8 + level * 4.3
        for x in (fx(i), fx(j)):
            scene.append(_line(x, y, x, y + 0.8, _INK, 0.22))
        scene.append(_line(fx(i), y, fx(j), y, _INK, 0.22))
        _label(scene, (fx(i) + fx(j)) / 2, y - 0.6, ann.get("label") or _sig_symbol(float(ann.get("p", 1))), abs(fx(i) - fx(j)) + 2, 6)
    return {"n_groups": len(groups), "n_points": sum(map(len, vals)), "errors": errors}


def _parameters(d):
    params = dict(d.get("params") or {})
    for key in ("r2", "rmse", "Rs", "Rct"):
        if d.get(key) is not None:
            params[key] = d[key]
    return params


def _curve(scene, spec, palette):
    data = spec["data"]
    ft = spec.get("figure_type", "scatter_fit")
    eis = ft == "nyquist_eis"
    series = data["series"] if ft == "kinetics_isotherm" else [data]
    if not series:
        raise ValueError('no experimental series')
    if eis:
        spec = dict(spec, x_label=spec.get("x_label") or "Z' (Ω)", y_label=spec.get("y_label") or "-Z'' (Ω)")
    curves, xs, ys, headers = [], [], [], []
    for i, d in enumerate(series):
        color = palette[i % len(palette)]
        x = _array(d["Z'" if eis else "x"])
        y = _array(d["-Z''" if eis else "y"], len(x))
        err = _array(d["yerr"], len(x)) if d.get("yerr") is not None else np.zeros_like(y)
        if np.any(err < 0):
            raise ValueError("Negative yerr")
        xs.append(x)
        ys.extend([y - err, y + err])
        xx, yy, lo, hi = None, None, None, None
        if d.get("fit_x") is not None or d.get("fit_y") is not None or ft == "scatter_fit":
            xx = _array(d["fit_x"])
            yy = _array(d["fit_y"], len(xx))
            xs.append(xx)
            ys.append(yy)
            if d.get("ci_lo") is not None or d.get("ci_hi") is not None:
                lo, hi = (_array(d[k], len(xx)) for k in ("ci_lo", "ci_hi"))
                if np.any(lo > hi):
                    raise ValueError('lower confidence limit exceeds upper limit')
                ys.extend([lo, hi])
        curves.append((color, x, y, err, xx, yy, lo, hi))
        if ft == "kinetics_isotherm":
            headers.append((str(d.get("label", f"series {i}")), color))
        if d.get("annotation"):
            headers.append((d["annotation"], None))
        for k, v in _parameters(d).items():
            if not isinstance(v, (int, float)):
                continue
            if k in ("Rs", "Rct"):
                text = [_run("R"), _run(k[1:], sub=True), _run(f" = {_fmt_num(v)} Ω")]
            elif k == "r2":
                text = [_run("R"), _run("2", sup=True), _run(f" = {_fmt_num(v, 4)}")]
            else:
                text = f"{'RMSE' if k == 'rmse' else k} = {_fmt_num(v)}"
            headers.append((text, None))
    fx, fy, _ = _axes(scene, spec, xs, ys, headers=headers, square=eis)
    for color, x, y, err, xx, yy, lo, hi in curves:
        if lo is not None:
            band = [(fx(a), fy(b)) for a, b in zip(xx, lo)]
            band.extend((fx(a), fy(b)) for a, b in zip(xx[::-1], hi[::-1]))
            scene.append(_polygon(band, color))
        if xx is not None:
            scene.append(_polyline([(fx(a), fy(b)) for a, b in zip(xx, yy)], stroke=color, sw=0.4))
    for color, x, y, err, *_ in curves:
        for a, b, e in zip(x, y, err):
            if e:
                _errorbar(scene, fx(a), fy(b - e), fy(b + e))
            scene.append(_circle(fx(a), fy(b), 0.55, fill=color, stroke=_INK, sw=0.15))
    return {"n_points": len(xs[0])} if ft != "kinetics_isotherm" else {"n_series": len(series)}


def _build_spectrum_deconv(scene, spec, palette):
    d = spec["data"]
    x = _array(d["x"])
    y = _array(d["y"], len(x))
    baseline = _array(d.get("baseline", np.zeros_like(y)), len(x))
    envelope = _array(d.get("envelope", y), len(x))
    components = [_array(c, len(x)) for c in d.get("components", [])]
    peaks = [float(p["center"]) for p in d.get("peaks", [])]
    headers = [(_fmt_num(p, 6), palette[i % len(palette)]) for i, p in enumerate(peaks)]
    fx, fy, _ = _axes(scene, spec, [x, *peaks], [y, baseline, envelope, *components], headers=headers)
    def points(values):
        return [(fx(a), fy(b)) for a, b in zip(x, values)]
    base = points(baseline)
    for i, component in enumerate(components):
        color = palette[i % len(palette)]
        pts = points(component)
        scene.append(_polygon(pts + base[::-1], color))
        scene.append(_polyline(pts, stroke=color, sw=0.2))
    for i, p in enumerate(peaks):
        scene.append(_line(fx(p), fy(min(baseline)), fx(p), fy(max(envelope)), palette[i % len(palette)], 0.2, dash="1,1"))
    if "baseline" in d:
        scene.append(_polyline(base, stroke=_ERR_GRAY, sw=0.25))
    scene.append(_polyline(points(y), stroke=_INK, sw=0.3))
    if "envelope" in d:
        scene.append(_polyline(points(envelope), stroke=palette[0], sw=0.4))
    return {"n_points": len(x), "n_peaks": len(peaks)}


def _build_multi_panel(scene, spec, palette):
    panels = spec["data"]["panels"]
    n = len(panels)
    if not 2 <= n <= 4:
        raise ValueError("multi_panel supports 2-4 panels")
    width, height = spec["_size"]
    title_offset = float(spec.get("_title_offset") or 0.0)
    avail_h = height - title_offset
    if avail_h < 12:
        raise ValueError("Panel height insufficient after title offset")
    cw, ch = width / 2, avail_h / math.ceil(n / 2)
    summaries = []
    for i, panel in enumerate(panels):
        if panel["figure_type"] == "multi_panel":
            raise ValueError("Nested multi_panel is unsupported")
        sub = []
        # Preserve aspect and scale all physical lengths together for compact grids.
        scale = min(1.0, cw / 48, ch / 40)
        size = (cw / scale, ch / scale)
        _label(sub, 1, 3, panel["label"], size[0] - 2, 8, "start")
        summaries.append(_build_single(sub, dict(panel, _size=size, _panel=True), palette))
        dx, dy = i % 2 * cw, title_offset + (i // 2) * ch
        for item in sub:
            for key in ("x", "x1", "x2", "cx"):
                if key in item:
                    item[key] = item[key] * scale + dx
            for key in ("y", "y1", "y2", "cy"):
                if key in item:
                    item[key] = item[key] * scale + dy
            for key in ("w", "h", "r", "sw", "size"):
                if key in item:
                    item[key] *= scale
            if "points" in item:
                item["points"] = [(x * scale + dx, y * scale + dy) for x, y in item["points"]]
        scene.extend(sub)
    return {"n_panels": n, "panels": summaries}


_BUILDERS = {
    "group_comparison": _build_group_comparison,
    "scatter_fit": _curve,
    "spectrum_deconv": _build_spectrum_deconv,
    "kinetics_isotherm": _curve,
    "nyquist_eis": _curve,
    "multi_panel": _build_multi_panel,
}


def _validate_dpi(dpi: Any) -> int:
    if isinstance(dpi, bool):
        raise ValueError("dpi must be an integer between 36 and 1200, not bool")
    if isinstance(dpi, float) and (not math.isfinite(dpi) or dpi != int(dpi)):
        raise ValueError("dpi must be an integer between 36 and 1200")
    try:
        dpi_i = int(dpi)
    except (TypeError, ValueError) as exc:
        raise ValueError("dpi must be an integer between 36 and 1200") from exc
    if not 36 <= dpi_i <= 1200:
        raise ValueError("dpi must be between 36 and 1200")
    return dpi_i


def _check_label_len(val: Any, field_name: str) -> None:
    if val is None:
        return
    if len(str(val)) > MAX_LABEL_LEN:
        raise ValueError(f"字段 {field_name} 长度超过上限（最多 {MAX_LABEL_LEN} 字符）。")


def _validate_figure_spec(spec: Any, *, _depth: int = 0) -> None:
    if not isinstance(spec, dict):
        raise ValueError("图表规格 spec 必须是对象。")
    ft = spec.get("figure_type", "scatter_fit")
    if not isinstance(ft, str) or ft not in _BUILDERS:
        raise ValueError(f"不支持的图表类型：{ft!r}，可选：{sorted(_BUILDERS.keys())}")
    for key in ("title", "x_label", "y_label", "label"):
        _check_label_len(spec.get(key), key)
    data = spec.get("data")
    if not isinstance(data, dict):
        raise ValueError("spec.data 必须是 JSON 对象。")
    _check_label_len(data.get("annotation"), "data.annotation")
    _check_label_len(data.get("label"), "data.label")
    if "dpi" in spec and spec["dpi"] is not None:
        _validate_dpi(spec["dpi"])
    if ft == "group_comparison":
        groups = data.get("groups")
        if not isinstance(groups, list) or not groups:
            raise ValueError("group_comparison 的 data.groups 必须是非空数组。")
        for idx, g in enumerate(groups):
            if not isinstance(g, dict):
                raise ValueError(f"group_comparison 的第 {idx + 1} 个分组必须是对象。")
            _check_label_len(g.get("label"), f"groups[{idx}].label")
            vals = g.get("values")
            if not isinstance(vals, (list, tuple, np.ndarray)) or len(vals) == 0:
                raise ValueError(f"group_comparison 的第 {idx + 1} 个分组缺少非空 values 数组。")
        anns = data.get("stat_annotations")
        if anns is not None:
            if not isinstance(anns, list):
                raise ValueError("stat_annotations 必须是数组。")
            for idx, ann in enumerate(anns):
                if isinstance(ann, dict):
                    _check_label_len(ann.get("label"), f"stat_annotations[{idx}].label")
    elif ft == "kinetics_isotherm":
        series = data.get("series")
        if not isinstance(series, list) or not series:
            raise ValueError("kinetics_isotherm 的 data.series 必须是非空数组。")
        for idx, s in enumerate(series):
            if not isinstance(s, dict):
                raise ValueError(f"kinetics_isotherm 的第 {idx + 1} 条序列必须是对象。")
            _check_label_len(s.get("label"), f"series[{idx}].label")
            _check_label_len(s.get("annotation"), f"series[{idx}].annotation")
    elif ft == "multi_panel":
        if _depth > 0:
            raise ValueError("Nested multi_panel is unsupported")
        panels = data.get("panels")
        if not isinstance(panels, list) or not (2 <= len(panels) <= 4):
            raise ValueError("multi_panel 的 data.panels 必须是包含 2-4 个子图的数组。")
        for panel in panels:
            _validate_figure_spec(panel, _depth=_depth + 1)
    elif ft == "nyquist_eis":
        x_key = "Z'" if "Z'" in data else "x"
        y_key = "-Z''" if "-Z''" in data else "y"
        if not isinstance(data.get(x_key), (list, tuple, np.ndarray)) or not isinstance(data.get(y_key), (list, tuple, np.ndarray)):
            raise ValueError("nyquist_eis 需要数值数组 Z'/-Z''（或 x/y）。")
    else:
        # scatter_fit / spectrum_deconv
        if not isinstance(data.get("x"), (list, tuple, np.ndarray)) or not isinstance(data.get("y"), (list, tuple, np.ndarray)):
            raise ValueError(f"{ft} 需要数值数组 data.x 与 data.y。")


def _build_single(scene, spec, palette):
    ft = spec.get("figure_type", "scatter_fit")
    if ft not in _BUILDERS:
        raise ValueError(f"unknown figure_type: {ft}")
    if not spec.get("_panel") and bool(spec.get("show_title", False)):
        title_text = str(spec.get("title") or "").strip()
        if title_text:
            w_mm, _ = spec["_size"]
            _label(scene, w_mm / 2.0, 4.0, title_text, max(6.0, w_mm - 4.0), 7.5, "middle")
            spec = dict(spec, _title_offset=5.2)
    return _BUILDERS[ft](scene, spec, palette)


# --------------------------------------------------------------------------- #
# Data summary / captions / CSV / latex / matplotlib script                    #
# --------------------------------------------------------------------------- #

def _data_summary(ft: str, data: Dict[str, Any], meta: Dict[str, Any]) -> Dict[str, Any]:
    summary: Dict[str, Any] = {"figure_type": ft}
    summary.update(meta)
    if ft == "group_comparison":
        summary["groups"] = [{"label": g.get("label", ""),
                              "n": len(g["values"]),
                              "mean": float(np.mean(g["values"]))}
                             for g in data["groups"]]
    elif ft in ("scatter_fit", "spectrum_deconv"):
        summary["n_points"] = len(data["x"])
    return summary


def _caption(ft: str, data: Dict[str, Any], preset: str, lang: str) -> str:
    if ft == 'multi_panel':
        return ' '.join(f"{panel['label']} " + _caption(panel['figure_type'], panel['data'], preset, lang)
                        for panel in data['panels'])
    if ft == 'group_comparison':
        sizes = ', '.join(str(len(g['values'])) for g in data['groups'])
        kind = str(data.get('error','sd')).lower()
        label = {'ci95':'95% CI','sd':'SD','sem':'SEM','none':''}[kind]
        en = f'Group means and individual observations (n = {sizes}, respectively).'
        zh = f'各组均值与单次观测值（各组样本量依次为 {sizes}）。'
        if label:
            en += f' Error bars show {label} where estimable.'
            zh += f' 误差棒表示 {label}，仅在可估计时显示。'
        if any('p' in a and not a.get('label') for a in data.get('stat_annotations', [])):
            en += ' Supplied P values are marked * P < 0.05, ** P < 0.01, *** P < 0.001, ns otherwise.'
            zh += ' 按所提供的 P 值标注，* P < 0.05，** P < 0.01，*** P < 0.001，其余为 ns。'
    elif ft == 'spectrum_deconv':
        count = len(data.get('components', []))
        en, zh = 'Measured spectrum.', '实测谱线。'
        if count:
            en += f' Shaded areas show {count} fitted components relative to the baseline.'
            zh += f' 阴影表示相对基线的 {count} 个分峰。'
    else:
        series = data.get('series',[data])
        en,zh = {'nyquist_eis':('Nyquist plot with equal axis scales.', '等比例 Nyquist 阻抗图。'),
                 'kinetics_isotherm':('Kinetic or equilibrium measurements.', '动力学或平衡实验数据。'),
                 'scatter_fit':('Observed values and fitted curve.', '实验观测值与拟合曲线。')}[ft]
        if ft != 'scatter_fit' and any(s.get('fit_x') is not None for s in series):
            en += ' Lines indicate supplied fits.'
            zh += ' 曲线表示所提供的拟合结果。'
        if any(s.get('ci_lo') is not None for s in series):
            en += ' Shading indicates the supplied 95% confidence band.'
            zh += ' 阴影表示所提供的 95% 置信带。'
    return zh if lang == 'zh' else en


def _build_csv(ft: str, data: Dict[str, Any]) -> str:
    # Separate raw and fit rows: their sampling grids need not coincide.
    rows = []
    panels = data["panels"] if ft == "multi_panel" else [{"figure_type": ft, "data": data}]
    for number, panel in enumerate(panels, 1):
        kind, d = panel["figure_type"], panel["data"]
        context = dict(panel_index=number, panel=panel.get("label", ""), figure_type=kind)

        def add(record, index, **fields):
            rows.append(dict(context, record=record, index=index, **fields))

        if kind == "group_comparison":
            for i, g in enumerate(d["groups"]):
                for j, value in enumerate(g["values"]):
                    add("raw", j, group_index=i, group=g.get("label", f"G{i}"), value=value,
                        error=d.get("error", "sd"))
            for i, ann in enumerate(d.get("stat_annotations", [])):
                add("stat_annotations", i, pair=json.dumps(ann["pair"], ensure_ascii=False),
                    p=ann.get("p"), label=ann.get("label"))
            continue
        for i, series in enumerate(d["series"] if kind == "kinetics_isotherm" else [d]):
            if kind == "kinetics_isotherm":
                context.update(series_index=i, series=series.get("label", f"series {i}"))
            keys = ("Z'", "-Z''") if kind == "nyquist_eis" else ("x", "y")
            for j in range(len(series[keys[0]])):
                values = {k: series[k][j] for k in (*keys, "yerr", "baseline", "envelope")
                          if series.get(k) is not None}
                for k, comp in enumerate(series.get("components", [])):
                    values[f"component_{k + 1}"] = comp[j]
                add("raw", j, **values)
            for j, x in enumerate(series.get("fit_x") or []):
                add("fit", j, fit_x=x, **{k: series[k][j] for k in ("fit_y", "ci_lo", "ci_hi")
                                         if series.get(k) is not None})
            for j, peak in enumerate(series.get("peaks", [])):
                add("peak", j, center=peak["center"], peak=json.dumps(peak, ensure_ascii=False))
            for j, (key, value) in enumerate(_parameters(series).items()):
                add("parameter", j, parameter=key, value=json.dumps(value, ensure_ascii=False)
                    if isinstance(value, (dict, list)) else value)
    buf = io.StringIO(newline="")
    writer = csv.DictWriter(buf, fieldnames=list(dict.fromkeys(k for row in rows for k in row)))
    writer.writeheader()
    writer.writerows(rows)
    return buf.getvalue()


def _matplotlib_script(spec, meta):
    payload = json.dumps(spec, ensure_ascii=False, allow_nan=False)
    return (
        "# Edit spec['data'] and colors below, then run with NumPy and Matplotlib.\n"
        "import json\nimport numpy as np\nimport matplotlib.pyplot as plt\n"
        f"spec = json.loads({payload!r})\n"
        f"colors = {PALETTES[spec['palette']]!r}\n"
        f"summary = {meta!r}\n"
    ) + r'''
plt.rcParams.update({'font.size': 7, 'svg.fonttype': 'none', 'xtick.direction': 'in', 'ytick.direction': 'in'})
panels = spec['data']['panels'] if spec['figure_type'] == 'multi_panel' else [spec]
cols = min(2, len(panels))
fig, axes = plt.subplots((len(panels) + cols - 1) // cols, cols, squeeze=False,
                         figsize=np.array(spec['_size']) / 25.4, constrained_layout=True)
for i, (ax, panel) in enumerate(zip(axes.flat, panels)):
    kind, d = panel['figure_type'], panel['data']
    info = summary['panels'][i] if len(panels) > 1 else summary
    notes = []
    if len(panels) > 1:
        ax.set_title(panel['label'], loc='left', fontweight='bold', fontsize=8)
    if kind == 'group_comparison':
        groups = d['groups']
        labels = [g.get('label', f'G{j}') for j, g in enumerate(groups)]
        for j, g in enumerate(groups):
            values = np.asarray(g['values'], float)
            err = info['errors'][j]
            ax.bar(j, values.mean(), width=.55, yerr=err, capsize=2, edgecolor='black',
                   color=colors[j % len(colors)])
            offsets = np.random.default_rng(42+j).permutation(np.linspace(-.21, .21, len(values)))
            ax.scatter(j + (offsets if len(values) > 1 else np.zeros(1)), values, s=6, c='black', zorder=4)
        ax.set_xticks(range(len(groups)), labels)
        ax.axhline(0, lw=.6, c='black')
        low, high = ax.get_ylim()
        gap = (high-low)*.15
        annotations = d.get('stat_annotations', [])
        for j, ann in enumerate(annotations):
            a, b = [labels.index(k) if k in labels else int(k) for k in ann['pair']]
            y = high + gap * j
            ax.plot([a,a,b,b], [y-gap*.15,y,y,y-gap*.15], color='black', lw=.7)
            p = float(ann.get('p', 1))
            mark = '***' if p < .001 else '**' if p < .01 else '*' if p < .05 else 'ns'
            ax.text((a+b)/2, y, ann.get('label') or mark, ha='center', va='bottom')
        ax.set_ylim(low, high + len(annotations)*gap)
    elif kind == 'spectrum_deconv':
        x = d['x']
        for j, component in enumerate(d.get('components', [])):
            color = colors[j % len(colors)]
            ax.fill_between(x, d.get('baseline', 0), component, color=color, alpha=.22)
            ax.plot(x, component, color=color, lw=.6)
        ax.plot(x, d['y'], color='black', lw=.8)
        if 'baseline' in d:
            ax.plot(x, d['baseline'], color='gray', lw=.7)
        if 'envelope' in d:
            ax.plot(x, d['envelope'], color=colors[0], lw=1)
        for j, peak in enumerate(d.get('peaks', [])):
            ax.axvline(peak['center'], ls='--', lw=.5, color=colors[j % len(colors)], label=str(peak['center']))
    else:
        eis = kind == 'nyquist_eis'
        for j, series in enumerate(d['series'] if kind == 'kinetics_isotherm' else [d]):
            color = colors[j % len(colors)]
            x, y = (series["Z'"], series["-Z''"]) if eis else (series['x'], series['y'])
            if series.get('ci_lo') is not None:
                ax.fill_between(series['fit_x'], series['ci_lo'], series['ci_hi'], color=color, alpha=.22)
            if series.get('fit_x') is not None:
                ax.plot(series['fit_x'], series['fit_y'], color=color, lw=1)
            label = series.get('label', f'series {j}') if kind == 'kinetics_isotherm' else None
            ax.errorbar(x, y, yerr=series.get('yerr'), fmt='o', ms=3, capsize=2, color=color, label=label)
            params = dict(series.get('params') or {})
            params.update({k:series[k] for k in ('r2','rmse','Rs','Rct') if k in series})
            if series.get('annotation'):
                notes.append(str(series['annotation']))
            if params:
                notes.append('  '.join(f'{k}={v:.4g}' for k,v in params.items() if isinstance(v, (int,float))))
        if eis:
            ax.set_aspect('equal', adjustable='box')
            ax.set(xlabel="Z' (\u03A9)", ylabel="-Z'' (\u03A9)")
    if panel.get('x_label'):
        ax.set_xlabel(panel['x_label'])
    if panel.get('y_label'):
        ax.set_ylabel(panel['y_label'])
    if notes:
        ax.set_title('\n'.join(notes), loc='right', fontsize=6)
    if ax.get_legend_handles_labels()[0]:
        ax.legend(frameon=False, fontsize=6, loc='upper left', bbox_to_anchor=(1, 1))
for ax in list(axes.flat)[len(panels):]:
    ax.remove()
fig.savefig('figure.svg')
fig.savefig('figure.png', dpi=300)
plt.show()
'''


def _latex_snippet(spec: Dict[str, Any]) -> str:
    preset = spec.get("preset", "nature_single")
    w, h = PRESETS.get(preset, (89.0, 68.0))
    caption = _caption(spec.get("figure_type", "figure"), spec.get("data", {}),
                       preset, "en")
    escapes = {'%': r'\%', '<': '$<$', '>': '$>$', '_': r'\_', '&': r'\&', '#': r'\#',
               '{': r'\{', '}': r'\}', '$': r'\$', '\\': r'\textbackslash{}',
               '^': r'\textasciicircum{}', '~': r'\textasciitilde{}'}
    caption = ''.join(escapes.get(c, c) for c in caption)
    return (
        "\\begin{figure}[htbp]\n"
        "  \\centering\n"
        f"  \\includegraphics[width={w:.1f}mm]{{figure.png}}\n"
        f"  \\caption{{{caption}}}\n"
        f"  \\label{{fig:{preset}}}\n"
        "\\end{figure}\n"
    )


# --------------------------------------------------------------------------- #
# Public API                                                                   #
# --------------------------------------------------------------------------- #

def _plain(obj):
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    if isinstance(obj, np.generic):
        return obj.item()
    raise TypeError(f"Unsupported data type: {type(obj).__name__}")


def _normalize(spec):
    ft = spec.setdefault("figure_type", "scatter_fit")
    d = spec["data"]
    for key in ("Rs", "Rct"):
        if key in spec:
            d.setdefault(key, spec[key])
    for series in [d, *d.get("series", [])]:
        if series.get("converged") is False:
            raise ValueError("fit did not converge; resolve fit diagnostics before plotting")
        series.pop("reproduce_python", None)
        for axis in ("x", "y"):
            if axis + "_fit" in series:
                series.setdefault("fit_" + axis, series[axis + "_fit"])
    if ft == 'nyquist_eis':
        if 'x' in d:
            d.setdefault("Z'", d['x'])
        if 'y' in d:
            d.setdefault("-Z''", d['y'])
    if ft == "multi_panel":
        for i, panel in enumerate(d["panels"]):
            panel["label"] = str(panel.get("label") or f"({chr(97 + i)})")
            _normalize(panel)


def _resolve_spec(spec):
    default = "nature_double" if spec.get("figure_type") in ("multi_panel", "spectrum_deconv") else "nature_single"
    preset = spec.get("preset", default)
    palette = spec.get("palette", "okabe_ito")
    return preset if preset in PRESETS else default, palette if palette in PALETTES else "okabe_ito"


def _prepare(spec):
    _validate_figure_spec(spec)
    preset, palette = _resolve_spec(spec)
    clean = json.loads(json.dumps(spec, default=_plain, allow_nan=False))
    _normalize(clean)
    clean.update(preset=preset, palette=palette, _size=PRESETS[preset])
    scene = []
    meta = _build_single(scene, clean, PALETTES[palette])
    return clean, scene, meta


def render_publication_figure(spec: Dict[str, Any]) -> Dict[str, Any]:
    if not isinstance(spec, dict):
        w, h = PRESETS["nature_single"]
        return dict(ok=False, error="图表规格 spec 必须是对象。", preset="nature_single", palette="okabe_ito", width_mm=w, height_mm=h, dpi=300)
    preset, palette = _resolve_spec(spec)
    w, h = PRESETS[preset]
    result = dict(preset=preset, palette=palette, width_mm=w, height_mm=h, dpi=300)
    try:
        spec, scene, meta = _prepare(spec)
        ft, data = spec["figure_type"], spec["data"]
        svg = _scene_to_svg(scene, w, h)
        png = _scene_to_png(scene, w, h, 300)
        warnings = []
        if any(item["type"] == "text" and item["size"] < 5*_MM_PER_PT for item in scene):
            warnings.append("Small text at publication size; shorten labels or use a larger preset")
        for panel in data.get("panels", [spec]):
            d = panel["data"]
            if any(len(g["values"]) < 3 for g in d.get("groups", [])):
                warnings.append("group with n<3: error bars may be unreliable")
            if panel["figure_type"] == "scatter_fit" and len(d["x"]) < 3:
                warnings.append("few data points; fit may be underdetermined")
        result.update(ok=True, svg=svg, svg_text=svg,
                      png_base64=base64.b64encode(png).decode("ascii"),
                      caption_suggestion=_caption(ft, data, preset, "en"),
                      matplotlib_script=_matplotlib_script(spec, meta),
                      data_summary=_data_summary(ft, data, meta), warnings=warnings)
    except Exception as exc:
        result.update(ok=False, error=str(exc))
    return result


def render_png_preview_bytes(spec: Dict[str, Any], dpi: int = 300) -> bytes:
    dpi_i = _validate_dpi(dpi)
    clean, scene, _ = _prepare(spec)
    return _scene_to_png(scene, *clean["_size"], dpi_i)


def build_paper_figure_bundle(spec: Dict[str, Any]) -> Dict[str, Any]:
    result = render_publication_figure(spec)
    if not result["ok"]:
        return dict(result, png_bytes=b"", csv_truth_text="", svg_text="")
    clean = json.loads(json.dumps(spec, default=_plain, allow_nan=False))
    _normalize(clean)
    ft, data = clean["figure_type"], clean["data"]
    preset = clean["preset"] = result["preset"]
    result.update(csv_truth_text=_build_csv(ft, data), latex_snippet=_latex_snippet(clean),
                  caption_zh=_caption(ft, data, preset, "zh"), caption_en=result["caption_suggestion"],
                  png_bytes=base64.b64decode(result["png_base64"]))
    return result
