"""Generate ProbeLab native application icons (.png, .ico, .icns) offline.

Prefers the committed 1024x1024 transparent-background master PNG
(`desktop/assets/probelab-icon-1024.png`) so CI across Windows, macOS, and Linux
produces crisp icons without requiring a browser. Falls back to a matching
pure-Pillow obsidian squircle + optical-probe 'P' renderer if the master is absent.
"""
from __future__ import annotations

import argparse
import math
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw

MASTER_PNG_PATH = (
    Path(__file__).resolve().parents[2] / "desktop" / "assets" / "probelab-icon-1024.png"
)


def _squircle_polygon(cx: float, cy: float, half: float, n: float = 5.2, steps: int = 200) -> list[tuple[float, float]]:
    pts: list[tuple[float, float]] = []
    for i in range(steps):
        t = 2.0 * math.pi * i / steps
        ct = math.cos(t)
        st = math.sin(t)
        x = cx + half * math.copysign(abs(ct) ** (2.0 / n), ct)
        y = cy + half * math.copysign(abs(st) ** (2.0 / n), st)
        pts.append((x, y))
    return pts


def render_brand_rgba(size: int = 1024) -> Image.Image:
    """Pure-Pillow fallback matching ProbeLab's obsidian squircle + optical-probe 'P' mark."""
    scale = 2
    s = size * scale
    k = s / 1024.0

    # Vertical obsidian/graphite gradient masked by the superellipse squircle
    grad = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    gdraw = ImageDraw.Draw(grad)
    top_rgb = (35, 38, 45)
    mid_rgb = (23, 25, 30)
    bot_rgb = (14, 16, 20)
    for y in range(s):
        t = y / max(1, s - 1)
        if t <= 0.46:
            u = t / 0.46
            r = round(top_rgb[0] + (mid_rgb[0] - top_rgb[0]) * u)
            g = round(top_rgb[1] + (mid_rgb[1] - top_rgb[1]) * u)
            b = round(top_rgb[2] + (mid_rgb[2] - top_rgb[2]) * u)
        else:
            u = (t - 0.46) / 0.54
            r = round(mid_rgb[0] + (bot_rgb[0] - mid_rgb[0]) * u)
            g = round(mid_rgb[1] + (bot_rgb[1] - mid_rgb[1]) * u)
            b = round(mid_rgb[2] + (bot_rgb[2] - mid_rgb[2]) * u)
        gdraw.line([(0, y), (s, y)], fill=(r, g, b, 255))

    mask = Image.new("L", (s, s), 0)
    mdraw = ImageDraw.Draw(mask)
    outer_pts = _squircle_polygon(512.0 * k, 512.0 * k, (512.0 - 48.0) * k, n=5.2)
    mdraw.polygon(outer_pts, fill=255)

    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    img.paste(grad, (0, 0), mask)
    draw = ImageDraw.Draw(img, "RGBA")

    # Subtle outer dial reference ring and cardinal micro-ticks
    cx, cy = 548.0 * k, 420.0 * k
    r_dial = 274.0 * k
    draw.ellipse(
        [cx - r_dial, cy - r_dial, cx + r_dial, cy + r_dial],
        outline=(255, 255, 255, 12),
        width=max(1, round(3.5 * k)),
    )
    tick_w = max(1, round(5.5 * k))
    draw.line([(cx, cy - 298.0 * k), (cx, cy - 258.0 * k)], fill=(154, 156, 168, 76), width=tick_w)
    draw.line([(cx + 258.0 * k, cy), (cx + 302.0 * k, cy)], fill=(154, 156, 168, 92), width=tick_w)
    draw.line([(cx, cy + 258.0 * k), (cx, cy + 298.0 * k)], fill=(154, 156, 168, 61), width=tick_w)

    # Architectural 'P' optical aperture: right-side open arcs + flat shoulders + vertical stem
    r_mid = 160.0 * k
    sw = 86.0 * k
    r_out = r_mid + sw / 2.0
    stem_x = 294.0 * k
    stem_r = stem_x + sw
    stem_top = cy - r_out
    stem_bot = 807.0 * k
    white = (248, 250, 252, 255)
    ring_box = [cx - r_out, cy - r_out, cx + r_out, cy + r_out]
    sw_i = max(1, round(sw))

    # Draw upper and lower right-half arcs leaving the East reticle gap (+-17.5 deg) open
    draw.arc(ring_box, start=-90.0, end=-17.5, fill=white, width=sw_i)
    draw.arc(ring_box, start=17.5, end=90.0, fill=white, width=sw_i)
    # Connect upper and lower flat shoulders flush into the vertical stem
    draw.rectangle([stem_r - 2.0 * k, cy - r_out, cx + 1.0 * k, cy - r_mid + sw / 2.0], fill=white)
    draw.rectangle([stem_r - 2.0 * k, cy + r_mid - sw / 2.0, cx + 1.0 * k, cy + r_out], fill=white)
    draw.rounded_rectangle([stem_x, stem_top, stem_r, stem_bot], radius=16.0 * k, fill=white)

    # Recessed inner lens collar
    r_lens = 88.0 * k
    draw.ellipse(
        [cx - r_lens, cy - r_lens, cx + r_lens, cy + r_lens],
        outline=(154, 156, 168, 64),
        width=max(1, round(4.5 * k)),
    )

    # Titanium micrometer probe needle aligned on East reticle axis
    draw.rounded_rectangle(
        [cx + 110.0 * k, cy - 9.0 * k, cx + 222.0 * k, cy + 9.0 * k],
        radius=9.0 * k,
        fill=(166, 171, 183, 255),
    )

    # High-contrast focal probe point
    r_dot = 45.0 * k
    draw.ellipse([cx - r_dot, cy - r_dot, cx + r_dot, cy + r_dot], fill=(250, 250, 252, 255))

    # Subtle inner rim highlight alpha-composited inside the squircle mask
    rim_layer = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    rdraw = ImageDraw.Draw(rim_layer, "RGBA")
    inner_pts = _squircle_polygon(512.0 * k, 512.0 * k, (512.0 - 52.5) * k, n=5.2)
    rdraw.line(inner_pts + [inner_pts[0]], fill=(255, 255, 255, 38), width=max(1, round(9.0 * k)), joint="curve")
    img = Image.alpha_composite(img, rim_layer)

    return img.resize((size, size), Image.Resampling.LANCZOS)


def load_master_rgba(size: int = 1024) -> tuple[Image.Image, str]:
    """Load the pre-rendered 1024x1024 master PNG when present; otherwise use Pillow fallback."""
    if MASTER_PNG_PATH.is_file():
        with Image.open(MASTER_PNG_PATH) as im:
            rgba = im.convert("RGBA")
            if rgba.size != (size, size):
                rgba = rgba.resize((size, size), Image.Resampling.LANCZOS)
            return rgba, f"master ({MASTER_PNG_PATH.name})"
    return render_brand_rgba(size), "pillow-fallback"


def generate_icons(out_dir: Path) -> dict[str, Path]:
    """Generate PNG (256, 512), ICO (Windows), and ICNS (macOS) icons inside `out_dir`."""
    out_dir.mkdir(parents=True, exist_ok=True)
    master, source = load_master_rgba(1024)
    print(f"source: {source}")

    png_512 = out_dir / "probelab-512.png"
    png_256 = out_dir / "probelab-256.png"
    master.resize((512, 512), Image.Resampling.LANCZOS).save(png_512, format="PNG")
    master.resize((256, 256), Image.Resampling.LANCZOS).save(png_256, format="PNG")

    ico_path = out_dir / "probelab.ico"
    ico_sizes = [(16, 16), (24, 24), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)]
    master.save(ico_path, format="ICO", sizes=ico_sizes)

    icns_path = out_dir / "probelab.icns"
    if sys.platform == "darwin" and shutil.which("iconutil"):
        iconset = out_dir / "probelab.iconset"
        if iconset.exists():
            shutil.rmtree(iconset)
        iconset.mkdir(parents=True, exist_ok=True)
        entries = [
            ("icon_16x16.png", 16),
            ("icon_16x16@2x.png", 32),
            ("icon_32x32.png", 32),
            ("icon_32x32@2x.png", 64),
            ("icon_128x128.png", 128),
            ("icon_128x128@2x.png", 256),
            ("icon_256x256.png", 256),
            ("icon_256x256@2x.png", 512),
            ("icon_512x512.png", 512),
            ("icon_512x512@2x.png", 1024),
        ]
        for fname, dim in entries:
            master.resize((dim, dim), Image.Resampling.LANCZOS).save(iconset / fname, format="PNG")
        subprocess.run(["iconutil", "-c", "icns", str(iconset), "-o", str(icns_path)], check=True)
        shutil.rmtree(iconset, ignore_errors=True)
    else:
        # Pure-Pillow ICNS fallback (also valid for cross-platform local checks)
        master.save(icns_path, format="ICNS")

    return {
        "png_256": png_256,
        "png_512": png_512,
        "ico": ico_path,
        "icns": icns_path,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Generate ProbeLab multi-platform app icons offline.")
    ap.add_argument("--out-dir", required=True, help="Output directory for generated icon assets.")
    args = ap.parse_args()
    paths = generate_icons(Path(args.out_dir).resolve())
    for k, p in paths.items():
        print(f"{k}: {p} ({p.stat().st_size} bytes)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
