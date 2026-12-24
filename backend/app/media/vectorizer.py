"""Clean-room raster-to-SVG vectorization and strict SVG security sanitizer."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import defusedxml.ElementTree as ET
from PIL import Image

MAX_SVG_BYTES = 16 * 1024 * 1024
ALLOWED_TAGS = {
    "svg", "g", "path", "rect", "circle", "ellipse", "line", "polyline", "polygon",
    "text", "tspan", "defs", "clipPath", "linearGradient", "radialGradient", "stop",
    "mask", "pattern", "use", "metadata", "title", "desc",
}


def validate_safe_svg(svg_text: str) -> str:
    if not isinstance(svg_text, str) or len(svg_text.encode("utf-8")) > MAX_SVG_BYTES:
        raise ValueError("SVG 超过 16 MiB 上限或内容无效。")
    if re.search(r"<!DOCTYPE|<!ENTITY|<\?xml-stylesheet", svg_text, re.I):
        raise ValueError("SVG 包含不允许的实体或外部样式表声明。")
    root = ET.fromstring(svg_text)
    if root.tag.rsplit("}", 1)[-1] != "svg":
        raise ValueError("根节点不是 <svg>。")
    for node in root.iter():
        tag = node.tag.rsplit("}", 1)[-1]
        if tag not in ALLOWED_TAGS:
            raise ValueError(f"SVG 包含不允许的元素：<{tag}>")
        for key, val in node.attrib.items():
            attr = key.rsplit("}", 1)[-1].lower()
            if attr.startswith("on") or (attr in {"href", "xlink:href"} and not val.startswith("#")):
                raise ValueError(f"SVG 包含不允许的脚本或外链属性：{attr}")
            if re.search(r"javascript:|expression\s*\(", val, re.I):
                raise ValueError("SVG 属性包含不允许的脚本表达式。")
    return svg_text


def vectorize_raster_bytes(data: bytes, max_colors: int = 10, max_grid: int = 128) -> tuple[str, int, int, int]:
    """Quantize a raster image into merged color-run SVG vector paths (fast pure-Python clean-room tracer)."""
    import io

    img = Image.open(io.BytesIO(data)).convert("RGBA")
    orig_w, orig_h = img.size
    scale = min(1.0, max_grid / max(orig_w, orig_h))
    gw = max(8, int(round(orig_w * scale)))
    gh = max(8, int(round(orig_h * scale)))
    small = img.resize((gw, gh), Image.Resampling.LANCZOS)

    # Quantize RGB channels while keeping alpha threshold
    rgb = small.convert("RGB").quantize(colors=max(2, min(24, max_colors)), method=Image.Quantize.MEDIANCUT)
    palette = rgb.getpalette() or []
    alpha = small.getchannel("A")
    px = rgb.load()
    ax = alpha.load()

    sx = orig_w / gw
    sy = orig_h / gh

    # Group horizontal runs by color index into merged SVG <path> commands
    color_paths: dict[str, list[str]] = {}
    for y in range(gh):
        x = 0
        while x < gw:
            if ax[x, y] < 32:
                x += 1
                continue
            ci = px[x, y]
            x0 = x
            while x < gw and ax[x, y] >= 32 and px[x, y] == ci:
                x += 1
            r, g, b = palette[ci * 3 : ci * 3 + 3]
            hex_c = f"#{r:02x}{g:02x}{b:02x}"
            rx = x0 * sx
            ry = y * sy
            rw = (x - x0) * sx + 0.35
            rh = sy + 0.35
            color_paths.setdefault(hex_c, []).append(f"M{rx:.1f},{ry:.1f}h{rw:.1f}v{rh:.1f}h{-rw:.1f}Z")

    lines = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {orig_w} {orig_h}" width="{orig_w}" height="{orig_h}">',
        "<g shape-rendering=\"crispEdges\">",
    ]
    for color, cmds in color_paths.items():
        lines.append(f'<path fill="{color}" d="{"".join(cmds)}"/>')
    lines.append("</g></svg>")
    svg = validate_safe_svg("\n".join(lines))
    return svg, orig_w, orig_h, len(color_paths)


def vectorize_raster_file(input_path: Path, output_path: Path, max_colors: int = 10) -> dict[str, Any]:
    svg, w, h, layers = vectorize_raster_bytes(input_path.read_bytes(), max_colors=max_colors)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(svg, encoding="utf-8")
    return {"output_path": str(output_path), "width": w, "height": h, "color_layers": layers, "bytes": len(svg.encode("utf-8"))}
