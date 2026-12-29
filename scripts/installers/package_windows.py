"""Package a built Windows x64 ProbeLab onedir tree into an NSIS per-user installer (.exe).

Produces:
- ProbeLab-<version>-Windows-x64-Setup.exe
- ProbeLab-<version>-Windows-x64-Setup.exe.sha256

Generates an exact per-file/per-directory NSIS uninstall manifest so uninstall NEVER performs a
blind recursive `RMDir /r "$INSTDIR"` and always preserves user data in `%LOCALAPPDATA%\\ProbeLab\\data`.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import subprocess
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
NSI_TEMPLATE = SCRIPT_DIR / "windows_installer.nsi"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _escape_nsis_path(rel_win: str) -> str:
    # Escape `$` for NSIS string literals (`$$`)
    return rel_win.replace("$", "$$")


def generate_uninstall_manifest(bundle_dir: Path, manifest_out: Path) -> dict[str, int]:
    """Generate exact Delete/RMDir instructions (files first, deepest dirs last, zero RMDir /r)."""
    bundle_dir = bundle_dir.resolve()
    files: list[str] = []
    dirs: list[str] = []
    for item in sorted(bundle_dir.rglob("*")):
        rel = item.relative_to(bundle_dir)
        rel_win = str(rel).replace("/", "\\")
        if item.is_file() or item.is_symlink():
            files.append(rel_win)
        elif item.is_dir():
            dirs.append(rel_win)

    # Sort directories deepest-first so non-recursive RMDir removes empty nested dirs cleanly
    dirs.sort(key=lambda d: (d.count("\\"), len(d)), reverse=True)

    lines = ["; Auto-generated exact uninstall manifest (no recursive RMDir /r)"]
    for f in files:
        lines.append(f'Delete "$INSTDIR\\{_escape_nsis_path(f)}"')
    for d in dirs:
        lines.append(f'RMDir "$INSTDIR\\{_escape_nsis_path(d)}"')
    manifest_out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return {"files": len(files), "dirs": len(dirs)}


def _find_makensis() -> str:
    found = shutil.which("makensis")
    if found:
        return found
    for cand in (
        r"C:\Program Files (x86)\NSIS\makensis.exe",
        r"C:\Program Files\NSIS\makensis.exe",
    ):
        if os.path.isfile(cand):
            return cand
    raise FileNotFoundError("makensis.exe (NSIS) not found on PATH or standard Windows install paths.")


def package_windows(
    *,
    bundle_dir: Path,
    icon_file: Path,
    version: str,
    out_dir: Path,
) -> dict:
    bundle_dir = bundle_dir.resolve()
    icon_file = icon_file.resolve()
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    if not (bundle_dir / "ProbeLab.exe").is_file():
        raise FileNotFoundError(f"ProbeLab.exe missing in {bundle_dir}")
    license_file = bundle_dir / "LICENSE"
    if not license_file.is_file():
        raise FileNotFoundError(f"LICENSE missing in {bundle_dir}")

    installer_name = f"ProbeLab-{version}-Windows-x64-Setup.exe"
    out_exe = out_dir / installer_name
    manifest_path = out_dir / "_uninstall_manifest.nsh"
    counts = generate_uninstall_manifest(bundle_dir, manifest_path)

    makensis = _find_makensis()
    cmd = [
        makensis,
        "/V3",
        f"/DAPP_VERSION={version}",
        f"/DAPP_SOURCE_DIR={bundle_dir}",
        f"/DOUT_FILE={out_exe}",
        f"/DICON_FILE={icon_file}",
        f"/DLICENSE_FILE={license_file}",
        f"/DUNINSTALL_MANIFEST={manifest_path}",
        str(NSI_TEMPLATE),
    ]
    try:
        subprocess.run(cmd, check=True)
    finally:
        if manifest_path.exists():
            manifest_path.unlink()

    if not out_exe.is_file():
        raise RuntimeError(f"Expected NSIS output missing: {out_exe}")

    sha = _sha256_file(out_exe)
    sha_path = out_dir / f"{installer_name}.sha256"
    sha_path.write_text(f"{sha}  {installer_name}\n", encoding="utf-8")

    return {
        "platform": "windows-x64",
        "installer_file": installer_name,
        "installer_path": str(out_exe),
        "bytes": out_exe.stat().st_size,
        "sha256": sha,
        "sha256_file": str(sha_path),
        "uninstall_manifest_counts": counts,
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Package Windows x64 NSIS per-user installer.")
    ap.add_argument("--bundle-dir", required=True, help="Path to PyInstaller dist/ProbeLab directory.")
    ap.add_argument("--icon", required=True, help="Path to probelab.ico.")
    ap.add_argument("--version", default="1.0.0")
    ap.add_argument("--out-dir", required=True)
    args = ap.parse_args()
    res = package_windows(
        bundle_dir=Path(args.bundle_dir),
        icon_file=Path(args.icon),
        version=args.version.strip(),
        out_dir=Path(args.out_dir),
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
