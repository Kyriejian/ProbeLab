"""Package a built macOS ProbeLab.app bundle into a standard drag-to-Applications DMG.

Produces:
- ProbeLab-<version>-macOS-<arch>.dmg   (arch: `arm64` or `x64`)
- ProbeLab-<version>-macOS-<arch>.dmg.sha256

Performs:
- Native architecture check (`lipo -archs`) against expected Mach-O arch (`arm64` / `x86_64`).
- Ad-hoc deep signature (`codesign --force --deep --sign -`) & strict verification
  (`codesign --verify --deep --strict`). Honest boundary: ad-hoc signed, NOT Apple-notarized.
- Standard read-only compressed UDZO DMG with `ProbeLab.app` + `Applications` symlink via `hdiutil`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _expected_macho_arch(arch_label: str) -> str:
    low = arch_label.lower()
    if low in ("arm64", "aarch64"):
        return "arm64"
    if low in ("x64", "x86_64", "amd64", "intel"):
        return "x86_64"
    raise ValueError(f"Unsupported macOS arch label: {arch_label}")


def package_macos(
    *,
    app_bundle: Path,
    version: str,
    arch_label: str,
    out_dir: Path,
) -> dict:
    app_bundle = app_bundle.resolve()
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    exe_path = app_bundle / "Contents" / "MacOS" / "ProbeLab"
    if not exe_path.is_file():
        raise FileNotFoundError(f"ProbeLab Mach-O executable missing inside bundle: {exe_path}")
    if not (app_bundle / "Contents" / "Info.plist").is_file():
        raise FileNotFoundError(f"Info.plist missing inside bundle: {app_bundle}")

    expected_macho = _expected_macho_arch(arch_label)
    lipo_out = subprocess.check_output(["lipo", "-archs", str(exe_path)], text=True).strip()
    archs = lipo_out.split()
    if expected_macho not in archs:
        raise RuntimeError(f"Architecture mismatch: expected {expected_macho}, got {lipo_out!r}")

    # Ad-hoc sign the app bundle cleanly (required on Apple Silicon; NOT Apple-notarized)
    subprocess.run(["codesign", "--force", "--deep", "--sign", "-", str(app_bundle)], check=True)
    subprocess.run(["codesign", "--verify", "--deep", "--strict", "--verbose=2", str(app_bundle)], check=True)

    norm_arch = "arm64" if expected_macho == "arm64" else "x64"
    dmg_name = f"ProbeLab-{version}-macOS-{norm_arch}.dmg"
    out_dmg = out_dir / dmg_name
    if out_dmg.exists():
        out_dmg.unlink()

    stage_dir = out_dir / f"_dmg_stage_{norm_arch}"
    if stage_dir.exists():
        shutil.rmtree(stage_dir)
    stage_dir.mkdir(parents=True, exist_ok=True)

    try:
        # Preserve symlinks and bundle permissions faithfully with `ditto`
        subprocess.run(["ditto", str(app_bundle), str(stage_dir / "ProbeLab.app")], check=True)
        os.symlink("/Applications", stage_dir / "Applications")

        subprocess.run(
            [
                "hdiutil",
                "create",
                "-volname",
                f"ProbeLab {version}",
                "-srcfolder",
                str(stage_dir),
                "-ov",
                "-format",
                "UDZO",
                str(out_dmg),
            ],
            check=True,
        )
    finally:
        shutil.rmtree(stage_dir, ignore_errors=True)

    if not out_dmg.is_file():
        raise RuntimeError(f"Expected DMG output missing: {out_dmg}")

    sha = _sha256_file(out_dmg)
    sha_path = out_dir / f"{dmg_name}.sha256"
    sha_path.write_text(f"{sha}  {dmg_name}\n", encoding="utf-8")

    return {
        "platform": f"macos-{norm_arch}",
        "macho_archs": archs,
        "signing": "ad-hoc (not Apple-notarized)",
        "installer_file": dmg_name,
        "installer_path": str(out_dmg),
        "bytes": out_dmg.stat().st_size,
        "sha256": sha,
        "sha256_file": str(sha_path),
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Package macOS ProbeLab.app into a standard DMG.")
    ap.add_argument("--app-bundle", required=True, help="Path to built ProbeLab.app bundle.")
    ap.add_argument("--version", default="1.0.0")
    ap.add_argument("--arch", required=True, choices=("arm64", "x64"))
    ap.add_argument("--out-dir", required=True)
    args = ap.parse_args()
    res = package_macos(
        app_bundle=Path(args.app_bundle),
        version=args.version.strip(),
        arch_label=args.arch,
        out_dir=Path(args.out_dir),
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
