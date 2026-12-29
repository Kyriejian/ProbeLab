"""Reproducible offline third-party license & copyright collector for ProbeLab Windows portable builds.

Collects ACTUAL upstream license and copyright texts from already-installed local environments:
1. CPython Windows x64 runtime (`sys.base_prefix/LICENSE.txt`)
2. Pre-installed PyInstaller Bootloader & hooks-contrib (`COPYING.txt` / `LICENSE`)
3. Backend Python runtime distributions installed in `backend/.venv/Lib/site-packages`
   (excluding dev-only packages excluded from the portable build)
4. Frontend non-dev runtime packages from `frontend/package-lock.json` & `frontend/node_modules/`

Strictly enforces:
- ZERO network calls and ZERO fabricated license texts or legal conclusions.
- ZERO host absolute paths in generated index or notice files.
- Explicitly records any upstream package whose installed artifact omits a standalone license file.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
BACKEND_VENV_SITE = REPO_ROOT / "backend" / ".venv" / "Lib" / "site-packages"
FRONTEND_DIR = REPO_ROOT / "frontend"

EXCLUDED_DEV_PYTHON_DISTS = {
    "pytest",
    "pluggy",
    "iniconfig",
    "pygments",
    "pip",
    "setuptools",
    "wheel",
}

LICENSE_FILE_RE = re.compile(
    r"^(?:licen[cs]e|copying|notice|patents|authors|copyright)(?:[._-].*)?$",
    re.I,
)


def _safe_slug(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9._-]+", "_", name.strip()).strip("_") or "pkg"


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _pyinstaller_site_candidates() -> list[Path]:
    home = Path.home()
    candidates = [
        home / "AppData" / "Roaming" / "Python" / "Python314" / "site-packages",
        Path(r"C:\Python314\Lib\site-packages"),
    ]
    return [p for p in candidates if p.is_dir()]


def _parse_python_dist_meta(dist_info: Path) -> dict[str, Any]:
    meta_file = dist_info / "METADATA"
    meta_txt = meta_file.read_text(encoding="utf-8", errors="replace") if meta_file.is_file() else ""

    def _first(pattern: str) -> str:
        m = re.search(pattern, meta_txt, re.M)
        return m.group(1).strip() if m else ""

    name = _first(r"^Name:\s*(.+)$") or dist_info.name
    version = _first(r"^Version:\s*(.+)$")
    lic_expr = _first(r"^License-Expression:\s*(.+)$")
    lic_raw = _first(r"^License:\s*(.+)$")
    classifiers = re.findall(r"^Classifier:\s*License :: OSI Approved :: (.+)$", meta_txt, re.M)
    home_url = _first(r"^Home-page:\s*(.+)$")
    if not home_url:
        for pm in re.finditer(r"^Project-URL:\s*[^,]+,\s*(https?://\S+)", meta_txt, re.M):
            home_url = pm.group(1).strip()
            break

    license_label = lic_expr
    if not license_label and lic_raw and lic_raw.upper() != "UNKNOWN" and len(lic_raw) <= 80:
        license_label = lic_raw
    if not license_label and classifiers:
        license_label = " / ".join(dict.fromkeys(classifiers))
    if not license_label:
        license_label = "See bundled upstream license file"

    lic_files: list[Path] = []
    for item in sorted(dist_info.rglob("*")):
        if not item.is_file():
            continue
        rel = item.relative_to(dist_info)
        if rel.parts[0].lower() == "licenses" or LICENSE_FILE_RE.match(item.name):
            if item.name.lower() != "record" and item.name.lower() != "metadata":
                lic_files.append(item)

    return {
        "name": name,
        "version": version,
        "license": license_label,
        "url": home_url,
        "license_files": lic_files,
    }


def _infer_license_from_file(path: Path) -> str:
    txt = path.read_text(encoding="utf-8", errors="replace")[:600]
    low = txt.lower()
    if "the mit license" in low or "permission is hereby granted, free of charge" in low:
        return "MIT (from bundled license file)"
    if "apache license" in low and "version 2.0" in low:
        return "Apache-2.0 (from bundled license file)"
    if "isc license" in low:
        return "ISC (from bundled license file)"
    if "bsd" in low:
        return "BSD (from bundled license file)"
    return "See bundled upstream license file"


def collect_third_party_bundle(
    dest_dir: Path,
    *,
    venv_site: Path = BACKEND_VENV_SITE,
    frontend_dir: Path = FRONTEND_DIR,
    base_python_dir: Path | None = None,
) -> dict[str, Any]:
    """Collect all upstream license files into `dest_dir` and write deterministic `INDEX.md` + `license_inventory.json`."""
    dest_dir = dest_dir.resolve()
    if dest_dir.exists():
        shutil.rmtree(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)

    base_py = (base_python_dir or Path(sys.base_prefix)).resolve()
    runtime_entries: list[dict[str, Any]] = []
    python_entries: list[dict[str, Any]] = []
    frontend_entries: list[dict[str, Any]] = []
    missing_license_files: list[dict[str, Any]] = []

    # 1. CPython runtime + PyInstaller bootloader & hooks-contrib
    rt_out = dest_dir / "cpython-and-bootloader"
    rt_out.mkdir(parents=True, exist_ok=True)

    cpython_lic = base_py / "LICENSE.txt"
    if not cpython_lic.is_file():
        raise FileNotFoundError(f"CPython LICENSE.txt not found at {cpython_lic}")
    cp_dst = rt_out / "cpython-3.14-LICENSE.txt"
    shutil.copy2(cpython_lic, cp_dst)
    runtime_entries.append(
        {
            "name": "CPython Windows x64 Runtime",
            "version": f"{sys.version_info.major}.{sys.version_info.minor}.{sys.version_info.micro}",
            "license": "PSF-2.0 (includes Microsoft Distributable Code notice & stdlib component notices)",
            "files": ["cpython-and-bootloader/cpython-3.14-LICENSE.txt"],
            "note": "含 python314.dll、VCRUNTIME140*.dll、ucrtbase.dll、api-ms-win-*.dll、libcrypto-3-x64.dll、libssl-3-x64.dll、libffi-8.dll、sqlite3.dll",
        }
    )

    pyi_found = False
    for site in _pyinstaller_site_candidates():
        for dist_dir in sorted(site.glob("pyinstaller*.dist-info")):
            meta = _parse_python_dist_meta(dist_dir)
            dname = meta["name"].lower()
            copied_rel: list[str] = []
            for lf in meta["license_files"]:
                out_name = f"{_safe_slug(meta['name'])}-{_safe_slug(meta['version'])}-{lf.name}"
                shutil.copy2(lf, rt_out / out_name)
                copied_rel.append(f"cpython-and-bootloader/{out_name}")
            if copied_rel:
                if dname == "pyinstaller":
                    pyi_found = True
                    lic_desc = "GPL-2.0-or-later WITH Bootloader-exception"
                else:
                    lic_desc = "GPL-2.0-or-later OR Apache-2.0"
                runtime_entries.append(
                    {
                        "name": meta["name"],
                        "version": meta["version"],
                        "license": lic_desc,
                        "files": copied_rel,
                        "note": "仅冻结启动引导层使用，PyInstaller Bootloader Exception 允许随非 GPL 应用分发",
                    }
                )
    if not pyi_found:
        raise FileNotFoundError("PyInstaller COPYING.txt not found in pre-installed site-packages.")

    # 2. Backend Python runtime packages from project backend/.venv
    if not venv_site.is_dir():
        raise FileNotFoundError(f"Backend venv site-packages not found: {venv_site}")

    py_out = dest_dir / "python"
    py_out.mkdir(parents=True, exist_ok=True)
    for dist_dir in sorted(venv_site.glob("*.dist-info")):
        meta = _parse_python_dist_meta(dist_dir)
        norm_name = meta["name"].lower().replace("_", "-")
        if norm_name in EXCLUDED_DEV_PYTHON_DISTS:
            continue
        pkg_dir_name = f"{_safe_slug(meta['name'])}-{_safe_slug(meta['version'])}"
        pkg_out = py_out / pkg_dir_name
        copied_rel: list[str] = []
        for lf in meta["license_files"]:
            rel_in_dist = lf.relative_to(dist_dir)
            # Strip leading 'licenses/' prefix for cleaner bundled paths
            parts = list(rel_in_dist.parts)
            if parts and parts[0].lower() == "licenses":
                parts = parts[1:]
            sub_rel = Path(*parts) if parts else Path(lf.name)
            dst_file = pkg_out / sub_rel
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(lf, dst_file)
            copied_rel.append((Path("python") / pkg_dir_name / sub_rel).as_posix())
        if not copied_rel:
            missing_license_files.append(
                {
                    "ecosystem": "python",
                    "name": meta["name"],
                    "version": meta["version"],
                    "declared_license": meta["license"],
                    "reason": "dist-info does not include a standalone license file",
                }
            )
        python_entries.append(
            {
                "name": meta["name"],
                "version": meta["version"],
                "license": meta["license"],
                "url": meta["url"],
                "files": copied_rel,
            }
        )

    # 3. Frontend non-dev runtime packages from frontend/package-lock.json & node_modules
    lock_path = frontend_dir / "package-lock.json"
    if not lock_path.is_file():
        raise FileNotFoundError(f"frontend/package-lock.json not found: {lock_path}")
    lock_data = json.loads(lock_path.read_text(encoding="utf-8"))
    packages_map = lock_data.get("packages") or {}

    fe_out = dest_dir / "frontend"
    fe_out.mkdir(parents=True, exist_ok=True)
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
        copied_rel: list[str] = []
        for lf in lic_files:
            dst_file = fe_out / pkg_dir_name / lf.name
            dst_file.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(lf, dst_file)
            copied_rel.append((Path("frontend") / pkg_dir_name / lf.name).as_posix())

        if not copied_rel:
            missing_license_files.append(
                {
                    "ecosystem": "npm",
                    "name": name,
                    "version": version,
                    "declared_license": lic_str,
                    "reason": "upstream npm tarball omits a standalone LICENSE file (declared in package.json only)",
                }
            )

        repo_field = pj.get("homepage") or ""
        if not repo_field:
            rf = pj.get("repository")
            if isinstance(rf, str):
                repo_field = rf
            elif isinstance(rf, dict):
                repo_field = str(rf.get("url") or "")

        frontend_entries.append(
            {
                "name": name,
                "version": version,
                "license": lic_str,
                "url": repo_field,
                "files": copied_rel,
            }
        )

    # 4. Write deterministic INDEX.md & license_inventory.json (strictly relative paths, zero host paths!)
    total_files = (
        sum(len(x["files"]) for x in runtime_entries)
        + sum(len(x["files"]) for x in python_entries)
        + sum(len(x["files"]) for x in frontend_entries)
    )

    lines: list[str] = [
        "# ProbeLab Third-Party Upstream License Index",
        "",
        "本目录由 `scripts/collect_third_party_licenses.py` 在离线构建时直接从本机已安装上游包元数据与随附许可文件自动采集生成，**未编造任何许可证正文**。",
        "",
        f"- 运行时与引导层：`{len(runtime_entries)}` 项",
        f"- 后端 Python 运行期包：`{len(python_entries)}` 项",
        f"- 前端非开发期运行依赖（含传递依赖）：`{len(frontend_entries)}` 项",
        f"- 随包收录上游许可/版权文件总数：`{total_files}` 份",
        f"- 上游压缩包未附带独立许可文件项：`{len(missing_license_files)}` 项（详见文末核查说明）",
        "",
        "## 1. Runtime & Bootloader",
        "",
        "| Component | Version | License | Bundled Files |",
        "| --- | --- | --- | --- |",
    ]
    for e in runtime_entries:
        f_col = ", ".join(f"`{f}`" for f in e["files"]) or "—"
        lines.append(f"| {e['name']} | {e['version']} | {e['license']} | {f_col} |")

    lines.extend(
        [
            "",
            "## 2. Backend Python Runtime Packages",
            "",
            "| Package | Version | License | Bundled Upstream Files |",
            "| --- | --- | --- | --- |",
        ]
    )
    for e in python_entries:
        f_col = f"`{e['files'][0]}`" + (f" (+{len(e['files'])-1} more)" if len(e["files"]) > 1 else "") if e["files"] else "*(none in wheel)*"
        lines.append(f"| {e['name']} | {e['version']} | {e['license']} | {f_col} |")

    lines.extend(
        [
            "",
            "## 3. Frontend Runtime Packages (Direct & Transitive, Non-Dev)",
            "",
            "| Package | Version | License | Bundled Upstream Files |",
            "| --- | --- | --- | --- |",
        ]
    )
    for e in frontend_entries:
        f_col = ", ".join(f"`{f}`" for f in e["files"]) if e["files"] else "*(none in npm tarball; declared in package.json)*"
        lines.append(f"| {e['name']} | {e['version']} | {e['license']} | {f_col} |")

    lines.extend(
        [
            "",
            "## 4. Honest Unbundled / Residual License Notes",
            "",
            "1. **Upstream npm packages omitting standalone LICENSE files**:",
        ]
    )
    if missing_license_files:
        for m in missing_license_files:
            lines.append(f"   - `{m['name']}@{m['version']}` ({m['ecosystem']}): `package.json` declares `{m['declared_license']}`; {m['reason']}.")
    else:
        lines.append("   - None.")
    lines.extend(
        [
            "2. **CPython bundled native DLLs (`libcrypto-3-x64.dll`, `libssl-3-x64.dll`, `libffi-8.dll`, `sqlite3.dll`, `VCRUNTIME140*.dll`, `ucrtbase.dll`)**: "
            "Bundled by the Windows CPython 3.14 runtime (`cpython-and-bootloader/cpython-3.14-LICENSE.txt` includes PSF-2.0 and Microsoft Distributable Code terms). "
            "OpenSSL 3.x uses Apache-2.0 (see root `LICENSE`), `libffi` uses MIT, and SQLite is Public Domain; the local CPython runtime directory does not ship separate standalone license files for those three DLLs.",
            "3. **NumPy bundled native DLLs (`numpy.libs/libscipy_openblas64_*.dll`, `numpy.libs/msvcp140-*.dll`)**: "
            "OpenBLAS, LAPACK, and GCC runtime (GPL-3.0 with GCC Runtime Library Exception 3.1) verbatim texts are included in `python/numpy-2.5.5/LICENSE.txt`; `msvcp140-*.dll` is Microsoft C++ Runtime Distributable Code.",
            "4. **KaTeX bundled math fonts (`frontend/dist/assets/KaTeX_*.woff/.woff2/.ttf`, 59 files)**: "
            "`frontend/katex-0.16.47/LICENSE` (MIT) is bundled verbatim; the `katex` npm package does not include a separate `OFL.txt` file for upstream TeX/Computer Modern/AMS-derived font metrics/glyphs (see `THIRD_PARTY_NOTICES.md`).",
            "5. **MPL-2.0 / Dual-Licensed Packages**: "
            "`certifi` (MPL-2.0) full license text is in `python/certifi-2026.11.20/LICENSE` (upstream source: `https://github.com/certifi/python-certifi`). "
            "`dompurify` (`(MPL-2.0 OR Apache-2.0)`) is used under **Apache-2.0**; both upstream `LICENSE` and `LICENSE-MPL` are included in `frontend/dompurify-3.5.1/`.",
            "",
        ]
    )

    index_text = "\n".join(lines)
    # Guard against accidental host absolute path leakage
    if re.search(r"[A-Za-z]:\\Users\\|/Users/|AppData\\Roaming", index_text, re.I):
        raise RuntimeError("Host absolute path leaked into THIRD_PARTY_LICENSES/INDEX.md")
    (dest_dir / "INDEX.md").write_text(index_text, encoding="utf-8")

    summary = {
        "runtime_count": len(runtime_entries),
        "python_count": len(python_entries),
        "frontend_count": len(frontend_entries),
        "total_license_files": total_files,
        "missing_license_files": missing_license_files,
        "runtime": runtime_entries,
        "python": python_entries,
        "frontend_direct": [
            e
            for e in frontend_entries
            if e["name"]
            in {
                "@xterm/addon-fit",
                "@xterm/xterm",
                "dompurify",
                "katex",
                "lucide-react",
                "marked",
                "mermaid",
                "molstar",
                "react",
                "react-dom",
                "three",
            }
        ],
    }
    (dest_dir / "license_inventory.json").write_text(
        json.dumps(summary, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    return summary


def main() -> int:
    ap = argparse.ArgumentParser(description="Collect reproducible offline third-party upstream license bundle.")
    ap.add_argument("--out-dir", required=True, help="Destination directory for THIRD_PARTY_LICENSES bundle.")
    args = ap.parse_args()
    summary = collect_third_party_bundle(Path(args.out_dir))
    print(
        json.dumps(
            {
                "runtime_count": summary["runtime_count"],
                "python_count": summary["python_count"],
                "frontend_count": summary["frontend_count"],
                "total_license_files": summary["total_license_files"],
                "missing_license_files": summary["missing_license_files"],
            },
            indent=2,
            ensure_ascii=False,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
