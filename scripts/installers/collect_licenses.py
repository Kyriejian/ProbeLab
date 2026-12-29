"""Cross-platform third-party license collector for CI & local installer builds (Windows / macOS / Linux).

Reuses the exact audit logic from `scripts/collect_third_party_licenses.py`, adapted cleanly so it:
- Works across Windows, macOS, and Linux Python layouts via `importlib.metadata` & `sysconfig`.
- Never hardcodes Windows user paths or local machine directories.
- Never fabricates license text; records any missing upstream files honestly in `INDEX.md`.
"""
from __future__ import annotations

import argparse
import json
import platform
import re
import shutil
import sys
from importlib import metadata as importlib_metadata
from pathlib import Path
from typing import Any

EXCLUDED_DEV_PYTHON_DISTS = {
    "pytest",
    "pluggy",
    "iniconfig",
    "pygments",
    "pip",
    "setuptools",
    "wheel",
    "pyinstaller",
    "pyinstaller-hooks-contrib",
    "altgraph",
    "pefile",
    "macholib",
    "pywin32-ctypes",
    "packaging-dev",
}

BOOTLOADER_DISTS = {
    "pyinstaller",
    "pyinstaller-hooks-contrib",
}

LICENSE_FILE_RE = re.compile(
    r"^(?:licen[cs]e|copying|notice|patents|authors|copyright)(?:[._-].*)?$",
    re.I,
)


def _safe_slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name.strip()).strip("_") or "pkg"


def _dist_info_path(dist: importlib_metadata.Distribution) -> Path | None:
    p = getattr(dist, "_path", None)
    if p is not None:
        cand = Path(str(p))
        if cand.is_dir():
            return cand
    return None


def _extract_dist_license_info(dist: importlib_metadata.Distribution) -> dict[str, Any]:
    meta = dist.metadata
    name = str(meta.get("Name") or getattr(dist, "name", "") or "unknown").strip()
    version = str(meta.get("Version") or getattr(dist, "version", "") or "").strip()
    lic_expr = str(meta.get("License-Expression") or "").strip()
    lic_raw = str(meta.get("License") or "").strip()
    classifiers = [
        c.split("License :: OSI Approved :: ", 1)[1].strip()
        for c in (meta.get_all("Classifier") or [])
        if "License :: OSI Approved :: " in c
    ]
    home_url = str(meta.get("Home-page") or "").strip()
    if not home_url:
        for pu in meta.get_all("Project-URL") or []:
            parts = pu.split(",", 1)
            if len(parts) == 2 and parts[1].strip().startswith(("http://", "https://")):
                home_url = parts[1].strip()
                break

    license_label = lic_expr
    if not license_label and lic_raw and lic_raw.upper() != "UNKNOWN" and len(lic_raw) <= 80:
        license_label = lic_raw
    if not license_label and classifiers:
        license_label = " / ".join(dict.fromkeys(classifiers))
    if not license_label:
        license_label = "See bundled upstream license file"

    lic_files: list[Path] = []
    dpath = _dist_info_path(dist)
    if dpath is not None:
        for item in sorted(dpath.rglob("*")):
            if not item.is_file():
                continue
            rel = item.relative_to(dpath)
            if rel.parts[0].lower() == "licenses" or LICENSE_FILE_RE.match(item.name):
                if item.name.lower() not in {"record", "metadata", "wheel", "installer"}:
                    lic_files.append(item)

    return {
        "name": name,
        "version": version,
        "license": license_label,
        "url": home_url,
        "dist_info": dpath,
        "license_files": lic_files,
    }


def _infer_license_from_file(path: Path) -> str:
    txt = path.read_text(encoding="utf-8", errors="replace")[:600].lower()
    if "the mit license" in txt or "permission is hereby granted, free of charge" in txt:
        return "MIT (from bundled license file)"
    if "apache license" in txt and "version 2.0" in txt:
        return "Apache-2.0 (from bundled license file)"
    if "isc license" in txt:
        return "ISC (from bundled license file)"
    if "bsd" in txt:
        return "BSD (from bundled license file)"
    return "See bundled upstream license file"


def _find_cpython_license_file() -> Path | None:
    base = Path(sys.base_prefix).resolve()
    candidates = [
        base / "LICENSE.txt",
        base / "LICENSE",
        base / "share" / "doc" / f"python{sys.version_info.major}.{sys.version_info.minor}" / "copyright",
        Path(f"/usr/share/doc/python{sys.version_info.major}.{sys.version_info.minor}/copyright"),
    ]
    for c in candidates:
        if c.is_file():
            return c
    return None


def collect_cross_platform_licenses(
    dest_dir: Path,
    *,
    frontend_dir: Path,
) -> dict[str, Any]:
    """Collect actual upstream license files for CPython, PyInstaller, Python deps, and npm deps."""
    dest_dir = dest_dir.resolve()
    if dest_dir.exists():
        shutil.rmtree(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)

    rt_out = dest_dir / "cpython-and-bootloader"
    py_out = dest_dir / "python"
    fe_out = dest_dir / "frontend"
    for d in (rt_out, py_out, fe_out):
        d.mkdir(parents=True, exist_ok=True)

    runtime_entries: list[dict[str, Any]] = []
    python_entries: list[dict[str, Any]] = []
    frontend_entries: list[dict[str, Any]] = []
    missing_license_files: list[dict[str, Any]] = []

    py_ver = f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}"
    cpython_lic = _find_cpython_license_file()
    if cpython_lic is not None:
        cp_dst = rt_out / f"cpython-{py_ver}-LICENSE.txt"
        shutil.copy2(cpython_lic, cp_dst)
        runtime_entries.append(
            {
                "name": f"CPython ({platform.system()} {platform.machine()})",
                "version": py_ver,
                "license": "PSF-2.0",
                "files": [f"cpython-and-bootloader/{cp_dst.name}"],
            }
        )
    else:
        runtime_entries.append(
            {
                "name": f"CPython ({platform.system()} {platform.machine()})",
                "version": py_ver,
                "license": "PSF-2.0 (see https://docs.python.org/3/license.html)",
                "files": [],
            }
        )
        missing_license_files.append(
            {
                "ecosystem": "cpython",
                "name": "CPython",
                "version": py_ver,
                "declared_license": "PSF-2.0",
                "reason": "runner Python installation does not ship a standalone LICENSE.txt in sys.base_prefix",
            }
        )

    # Enumerate installed Python distributions cleanly via importlib.metadata
    seen_py: set[str] = set()
    for dist in sorted(
        importlib_metadata.distributions(),
        key=lambda d: str(d.metadata.get("Name") or getattr(d, "name", "")).lower(),
    ):
        info = _extract_dist_license_info(dist)
        norm = info["name"].lower().replace("_", "-")
        if norm in seen_py:
            continue
        seen_py.add(norm)

        if norm in BOOTLOADER_DISTS:
            copied: list[str] = []
            for lf in info["license_files"]:
                out_name = f"{_safe_slug(info['name'])}-{_safe_slug(info['version'])}-{lf.name}"
                shutil.copy2(lf, rt_out / out_name)
                copied.append(f"cpython-and-bootloader/{out_name}")
            lic_label = (
                "GPL-2.0-or-later WITH Bootloader-exception"
                if norm == "pyinstaller"
                else "GPL-2.0-or-later OR Apache-2.0"
            )
            runtime_entries.append(
                {
                    "name": info["name"],
                    "version": info["version"],
                    "license": lic_label,
                    "files": copied,
                }
            )
            continue

        if norm in EXCLUDED_DEV_PYTHON_DISTS:
            continue

        pkg_dir_name = f"{_safe_slug(info['name'])}-{_safe_slug(info['version'])}"
        pkg_out = py_out / pkg_dir_name
        copied = []
        dpath = info["dist_info"]
        for lf in info["license_files"]:
            rel_in_dist = lf.relative_to(dpath) if dpath is not None else Path(lf.name)
            parts = list(rel_in_dist.parts)
            if parts and parts[0].lower() == "licenses":
                parts = parts[1:]
            sub_rel = Path(*parts) if parts else Path(lf.name)
            dst_file = pkg_out / sub_rel
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(lf, dst_file)
            copied.append((Path("python") / pkg_dir_name / sub_rel).as_posix())
        if not copied:
            missing_license_files.append(
                {
                    "ecosystem": "python",
                    "name": info["name"],
                    "version": info["version"],
                    "declared_license": info["license"],
                    "reason": "installed dist-info omits a standalone license file",
                }
            )
        python_entries.append(
            {
                "name": info["name"],
                "version": info["version"],
                "license": info["license"],
                "url": info["url"],
                "files": copied,
            }
        )

    # Enumerate frontend non-dev runtime packages from package-lock.json
    lock_path = frontend_dir / "package-lock.json"
    if lock_path.is_file():
        lock_data = json.loads(lock_path.read_text(encoding="utf-8"))
        packages_map = lock_data.get("packages") or {}
        seen_fe: set[tuple[str, str]] = set()
        for pkg_key, pkg_meta in sorted(packages_map.items()):
            if not pkg_key or pkg_meta.get("dev") is True:
                continue
            pkg_dir = frontend_dir / pkg_key
            pj_path = pkg_dir / "package.json"
            pj = json.loads(pj_path.read_text(encoding="utf-8", errors="replace")) if pj_path.is_file() else {}
            name = str(pj.get("name") or pkg_key.split("node_modules/")[-1])
            version = str(pj.get("version") or pkg_meta.get("version") or "")
            if (name, version) in seen_fe:
                continue
            seen_fe.add((name, version))

            lic_val = pj.get("license") or pkg_meta.get("license") or ""
            if isinstance(lic_val, dict):
                lic_val = str(lic_val.get("type") or "")
            lic_str = str(lic_val).strip()

            lic_files: list[Path] = []
            if pkg_dir.is_dir():
                for child in sorted(pkg_dir.iterdir()):
                    if child.is_file() and LICENSE_FILE_RE.match(child.name):
                        lic_files.append(child)
            if not lic_str and lic_files:
                lic_str = _infer_license_from_file(lic_files[0])
            if not lic_str:
                lic_str = "UNDECLARED"

            pkg_dir_name = f"{_safe_slug(name)}-{_safe_slug(version)}"
            copied = []
            for lf in lic_files:
                dst_file = fe_out / pkg_dir_name / lf.name
                dst_file.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(lf, dst_file)
                copied.append((Path("frontend") / pkg_dir_name / lf.name).as_posix())
            if not copied:
                missing_license_files.append(
                    {
                        "ecosystem": "npm",
                        "name": name,
                        "version": version,
                        "declared_license": lic_str,
                        "reason": "upstream npm tarball omits a standalone LICENSE file (declared in package.json only)",
                    }
                )
            frontend_entries.append(
                {
                    "name": name,
                    "version": version,
                    "license": lic_str,
                    "files": copied,
                }
            )

    total_files = (
        sum(len(x["files"]) for x in runtime_entries)
        + sum(len(x["files"]) for x in python_entries)
        + sum(len(x["files"]) for x in frontend_entries)
    )

    lines = [
        "# ProbeLab Third-Party Upstream License Index",
        "",
        "Collected reproducibly from installed build-environment packages without fabricating license text.",
        "",
        f"- Build target OS/Arch: `{platform.system()} {platform.machine()}`",
        f"- Runtime & Bootloader entries: `{len(runtime_entries)}`",
        f"- Backend Python runtime packages: `{len(python_entries)}`",
        f"- Frontend non-dev runtime packages: `{len(frontend_entries)}`",
        f"- Total bundled upstream license/copyright files: `{total_files}`",
        f"- Packages omitting standalone license files: `{len(missing_license_files)}`",
        "",
        "## 1. Runtime & Bootloader",
        "",
        "| Component | Version | License | Bundled Files |",
        "| --- | --- | --- | --- |",
    ]
    for e in runtime_entries:
        f_col = ", ".join(f"`{f}`" for f in e["files"]) or "*(not shipped in runner base dir)*"
        lines.append(f"| {e['name']} | {e['version']} | {e['license']} | {f_col} |")

    lines.extend(["", "## 2. Backend Python Runtime Packages", "", "| Package | Version | License | Bundled Files |", "| --- | --- | --- | --- |"])
    for e in python_entries:
        f_col = (
            f"`{e['files'][0]}`" + (f" (+{len(e['files']) - 1} more)" if len(e["files"]) > 1 else "")
            if e["files"]
            else "*(none in dist-info)*"
        )
        lines.append(f"| {e['name']} | {e['version']} | {e['license']} | {f_col} |")

    lines.extend(["", "## 3. Frontend Runtime Packages (Direct & Transitive, Non-Dev)", "", "| Package | Version | License | Bundled Files |", "| --- | --- | --- | --- |"])
    for e in frontend_entries:
        f_col = ", ".join(f"`{f}`" for f in e["files"]) if e["files"] else "*(none in npm tarball)*"
        lines.append(f"| {e['name']} | {e['version']} | {e['license']} | {f_col} |")

    lines.extend(["", "## 4. Residual Unbundled Notes", ""])
    if missing_license_files:
        for m in missing_license_files:
            lines.append(f"- `{m['name']}@{m['version']}` ({m['ecosystem']}): declared `{m['declared_license']}`; {m['reason']}.")
    else:
        lines.append("- None.")

    index_txt = "\n".join(lines) + "\n"
    if re.search(r"[A-Za-z]:\\Users\\|/Users/|/home/runner/", index_txt, re.I):
        raise RuntimeError("Host path leaked into THIRD_PARTY_LICENSES/INDEX.md")
    (dest_dir / "INDEX.md").write_text(index_txt, encoding="utf-8")

    summary = {
        "runtime_count": len(runtime_entries),
        "python_count": len(python_entries),
        "frontend_count": len(frontend_entries),
        "total_license_files": total_files,
        "missing_license_files": missing_license_files,
    }
    (dest_dir / "license_inventory.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return summary


def main() -> int:
    ap = argparse.ArgumentParser(description="Collect cross-platform third-party license bundle.")
    ap.add_argument("--frontend-dir", required=True)
    ap.add_argument("--out-dir", required=True)
    args = ap.parse_args()
    summary = collect_cross_platform_licenses(Path(args.out_dir), frontend_dir=Path(args.frontend_dir))
    print(json.dumps(summary, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
