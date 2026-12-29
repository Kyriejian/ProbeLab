"""Generate ProbeLab native application icons (.png, .ico, .icns) offline using Pillow.

Zero external downloads: renders ProbeLab's brand mark (dark rounded square, indigo ring,
white 'P' glyph, emerald status dot) at 1024x1024 and downsamples cleanly for every OS.
"""
from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from PIL import Image, ImageDraw


def render_brand_rgba(size: int = 1024) -> Image.Image:
    """Render ProbeLab brand icon cleanly at `size x size` using 2x supersampling."""
    scale = 2
    s = size * scale
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)

    # Coordinate helper from 64x64 viewBox (matches frontend/public/favicon.svg)
    def px(v: float) -> float:
        return v * (s / 64.0)

    # Dark rounded square background (#18181b)
    draw.rounded_rectangle(
        [px(4), px(4), px(60), px(60)],
        radius=px(14),
        fill=(24, 24, 27, 255),
    )
    # Indigo outer ring (#6366f1 @ 85% opacity)
    ring_w = max(1, round(px(3.5)))
    draw.ellipse(
        [px(13), px(13), px(51), px(51)],
        outline=(99, 102, 241, 217),
        width=ring_w,
    )
    # Bold geometric 'P' letterform (white)
    # Vertical stem: x in [24, 29], y in [20, 44]
    draw.rectangle([px(24), px(20), px(29), px(44)], fill=(255, 255, 255, 255))
    # Outer bowl: x in [28, 42.5], y in [20, 34.8]
    draw.rounded_rectangle(
        [px(26), px(20), px(42.5), px(34.8)],
        radius=px(7.4),
        fill=(255, 255, 255, 255),
    )
    # Inner bowl cutout (#18181b): x in [29, 37.9], y in [24, 30.8]
    draw.rounded_rectangle(
        [px(29), px(24.0), px(37.9), px(30.8)],
        radius=px(3.4),
        fill=(24, 24, 27, 255),
    )
    # Emerald accent dot (#10b981) centered at (46, 18), r=3.5
    draw.ellipse(
        [px(42.5), px(14.5), px(49.5), px(21.5)],
        fill=(16, 185, 129, 255),
    )

    return img.resize((size, size), Image.Resampling.LANCZOS)


def generate_icons(out_dir: Path) -> dict[str, Path]:
    """Generate PNG (256, 512), ICO (Windows), and ICNS (macOS) icons inside `out_dir`."""
    out_dir.mkdir(parents=True, exist_ok=True)
    master = render_brand_rgba(1024)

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
