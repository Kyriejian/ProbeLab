"""Cross-platform PyInstaller application builder for ProbeLab (Windows / macOS / Linux).

Designed for clean GitHub Actions runners (windows-2022/2025, macos-15, macos-15-intel, ubuntu-22.04/24.04)
and reproducible local builds:
- Operates ONLY on a temporary copy of `--source-dir` (never mutates the checked-out repository).
- Aligns UI (`App.tsx`, `frontend/package.json`), backend `/api/health` (`main.py`), and launcher
  (`launch.py`) to the requested release `--version` (e.g. `1.0.0`) inside the temporary copy only.
- Applies minimal cross-platform launcher/data-dir compatibility inside the temporary copy:
  * `launch.py`: recognizes both `1.x` and `2.x` in `classify_port_conflict`, strips macOS `-psn_*`
    LaunchServices flags, safely handles detached stdout/stderr on GUI `.app` launch, and opens the
    system browser cleanly on Windows/macOS/Linux.
  * `config.py`: uses `~/Library/Application Support/ProbeLab` on macOS (preserving legacy
    `~/.local/share/probelab` if it already exists), `%LOCALAPPDATA%\\ProbeLab\\data` on Windows,
    and `$XDG_DATA_HOME/probelab` on Linux.
- Builds `frontend/dist` (`npm ci && npm run build`), generates platform icons, runs PyInstaller
  (`--onedir`, `--windowed` `.app` bundle on macOS, `--console` on Windows/Linux), collects
  reproducible `THIRD_PARTY_LICENSES/`, and audits the staged tree against strict exclusion rules.
"""
from __future__ import annotations

import argparse
import json
import os
import platform
import plistlib
import re
import shutil
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

import collect_licenses  # noqa: E402
import make_icons  # noqa: E402

BUILTIN_SKILL_SLUGS = (
    "deep-literature-survey",
    "hypothesis-generation",
    "paper-reproduction",
    "peer-review",
    "scientific-slides",
    "scientific-visualization",
)

BUNDLED_AGENT_SCRIPTS = (
    "replicate_stats.py",
    "pair_regression.py",
    "train_table.py",
    "train_media.py",
)

HIDDEN_IMPORTS = (
    "app.main",
    "app.agents.claim_verification",
    "app.agents.compound_clause_audit",
    "app.agents.evidence_remediation",
    "app.agents.replication_audit",
    "app.agents.replication_research",
    "app.agents.research_diagnostics",
    "uvicorn.logging",
    "uvicorn.loops",
    "uvicorn.loops.auto",
    "uvicorn.loops.asyncio",
    "uvicorn.protocols",
    "uvicorn.protocols.http",
    "uvicorn.protocols.http.auto",
    "uvicorn.protocols.http.h11_impl",
    "uvicorn.protocols.websockets",
    "uvicorn.protocols.websockets.auto",
    "uvicorn.protocols.websockets.websockets_impl",
    "uvicorn.lifespan",
    "uvicorn.lifespan.on",
    "uvicorn.lifespan.off",
    "multipart",
    "python_multipart",
    "defusedxml",
    "defusedxml.ElementTree",
    "sqlite3",
    "email.mime.multipart",
    "email.mime.text",
    "email.mime.base",
)

EXCLUDED_MODULES = (
    "pytest",
    "_pytest",
    "pluggy",
    "iniconfig",
    "pygments",
    "Pygments",
    "tkinter",
    "_tkinter",
    "turtle",
    "unittest",
    "test",
    "doctest",
    "pdb",
    "PyInstaller",
    "pip",
    "setuptools",
    "wheel",
    "torch",
    "torchvision",
    "torchaudio",
    "tensorflow",
    "scipy",
    "pandas",
    "matplotlib",
    "sklearn",
    "cv2",
    "playwright",
    "mypy",
    "ruff",
    "IPython",
    "jupyter",
    "notebook",
)

FORBIDDEN_PATH_TOKENS = (
    "/.git/",
    "/.env",
    "config.json",
    ".sqlite3",
    ".sqlite3-wal",
    ".sqlite3-shm",
    ".gguf",
    "llama-server",
    "llama.cpp",
    "optional-model",
    "release-e2",
    "release-f1",
    "release-f2",
    "release-f3",
    "release-g1",
    "release-g2",
    "release-g3",
    "release-g4",
    "release-g5",
    "paper.pdf",
    "penguins.csv",
    "/workspaces/",
    "/runtime/",
    "/tests/",
    "pytest",
    "playwright",
    ".log",
)


def _normalize_target_os(raw: str) -> str:
    if raw and raw != "auto":
        return raw.lower()
    sys_name = platform.system().lower()
    if sys_name.startswith("win"):
        return "windows"
    if sys_name == "darwin":
        return "macos"
    return "linux"


def _copy_clean_source(source_dir: Path, dst_dir: Path) -> None:
    """Copy ONLY clean source directories required for building (zero runtime/workspaces/.git)."""
    if dst_dir.exists():
        shutil.rmtree(dst_dir)
    dst_dir.mkdir(parents=True, exist_ok=True)

    def _ignore(_dir: str, names: list[str]) -> set[str]:
        skip = {".git", ".venv", "venv", "__pycache__", ".pytest_cache", "node_modules", "dist", "runtime", "workspaces"}
        return {n for n in names if n in skip or n.endswith((".pyc", ".pyo", ".sqlite3", ".log"))}

    for sub in ("backend", "frontend", "skills"):
        src_sub = source_dir / sub
        if not src_sub.is_dir():
            raise FileNotFoundError(f"Required source directory missing: {src_sub}")
        shutil.copytree(src_sub, dst_dir / sub, ignore=_ignore)

    for root_file in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
        src_f = source_dir / root_file
        if not src_f.is_file():
            raise FileNotFoundError(f"Required root file missing: {src_f}")
        shutil.copy2(src_f, dst_dir / root_file)


def align_version_and_platform_compat(stage_src: Path, version: str) -> dict[str, Any]:
    """Align version strings & minimal cross-platform launcher/data-dir compat ONLY in the temp build copy."""
    changes: list[str] = []

    # 1. backend/app/main.py
    main_py = stage_src / "backend" / "app" / "main.py"
    main_txt = main_py.read_text(encoding="utf-8")
    new_main, n_main = re.subn(
        r'(app\s*=\s*FastAPI\([^)]*?\bversion=")([^"]+)(")',
        rf'\g<1>{version}\g<3>',
        main_txt,
        count=1,
    )
    if n_main != 1:
        raise RuntimeError("Failed to align FastAPI version in temporary copy of backend/app/main.py")
    main_py.write_text(new_main, encoding="utf-8")
    changes.append("backend/app/main.py: FastAPI version aligned")

    # 2. backend/launch.py (version + 1.x/2.x port conflict check + macOS -psn_* strip + browser opener)
    launch_py = stage_src / "backend" / "launch.py"
    launch_txt = launch_py.read_text(encoding="utf-8")
    launch_txt, n_lv = re.subn(
        r'(?m)^APP_VERSION\s*=\s*"[^"]+"',
        f'APP_VERSION = "{version}"',
        launch_txt,
        count=1,
    )
    if n_lv != 1:
        raise RuntimeError("Failed to align APP_VERSION in temporary copy of backend/launch.py")

    # Accept 1.x and 2.x versions in classify_port_conflict so v1.0.0 detects its own running instance!
    launch_txt = launch_txt.replace(
        'version_ok = str(info.get("version", "")).startswith(("1.8", "2."))',
        'version_ok = str(info.get("version", "")).startswith(("1.", "2."))',
    )

    # Cross-platform open_workspace (clean `open` on macOS, `xdg-open` fallback on Linux)
    old_open = """def open_workspace(url: str, desktop: bool) -> None:
    if desktop:
        for root in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
            if not os.getenv(root):
                continue
            for rel in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe"):
                binary = Path(os.environ[root]) / rel
                if binary.is_file():
                    subprocess.Popen([str(binary), "--app=" + url, "--window-size=1440,920"])
                    return
    webbrowser.open(url)"""
    new_open = """def open_workspace(url: str, desktop: bool) -> None:
    if os.name == "nt" and desktop:
        for root in ("ProgramFiles(x86)", "ProgramFiles", "LOCALAPPDATA"):
            if not os.getenv(root):
                continue
            for rel in ("Microsoft/Edge/Application/msedge.exe", "Google/Chrome/Application/chrome.exe"):
                binary = Path(os.environ[root]) / rel
                if binary.is_file():
                    subprocess.Popen([str(binary), "--app=" + url, "--window-size=1440,920"])
                    return
    if sys.platform == "darwin":
        try:
            subprocess.Popen(["/usr/bin/open", url])
            return
        except OSError:
            pass
    webbrowser.open(url)"""
    if old_open in launch_txt:
        launch_txt = launch_txt.replace(old_open, new_open, 1)

    # Strip macOS Finder LaunchServices `-psn_*` argument & guard detached stdio in GUI `.app` mode
    old_parse = "    options = parser.parse_args(argv)"
    new_parse = """    raw_argv = sys.argv[1:] if argv is None else list(argv)
    cleaned_argv = [a for a in raw_argv if not a.startswith("-psn_")]
    options = parser.parse_args(cleaned_argv)"""
    if old_parse in launch_txt:
        launch_txt = launch_txt.replace(old_parse, new_parse, 1)

    # Safe stdio redirect when launched as macOS GUI .app without controlling TTY
    old_stdio = """def _configure_stdio() -> None:
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass"""
    new_stdio = """def _configure_stdio() -> None:
    if sys.stdout is None:
        sys.stdout = open(os.devnull, "w", encoding="utf-8")
    if sys.stderr is None:
        sys.stderr = open(os.devnull, "w", encoding="utf-8")
    for stream in (sys.stdout, sys.stderr):
        if stream is not None and hasattr(stream, "reconfigure"):
            try:
                stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass"""
    if old_stdio in launch_txt:
        launch_txt = launch_txt.replace(old_stdio, new_stdio, 1)

    launch_py.write_text(launch_txt, encoding="utf-8")
    changes.append("backend/launch.py: version aligned + cross-platform browser/psn/1.x compat")

    # 2b. backend/app/agents/diagnostics_update.py (align APP_VERSION with release version)
    diag_py = stage_src / "backend" / "app" / "agents" / "diagnostics_update.py"
    if diag_py.is_file():
        diag_txt = diag_py.read_text(encoding="utf-8")
        new_diag, n_diag = re.subn(
            r'(?m)^APP_VERSION\s*=\s*"[^"]+"',
            f'APP_VERSION = "{version}"',
            diag_txt,
            count=1,
        )
        if n_diag != 1:
            raise RuntimeError(
                "Failed to align APP_VERSION in temporary copy of backend/app/agents/diagnostics_update.py"
            )
        diag_py.write_text(new_diag, encoding="utf-8")
        changes.append("backend/app/agents/diagnostics_update.py: APP_VERSION aligned")

    # 3. backend/app/config.py (macOS standard Application Support dir while preserving legacy ~/.local/share/probelab)
    cfg_py = stage_src / "backend" / "app" / "config.py"
    cfg_txt = cfg_py.read_text(encoding="utf-8")
    old_data_root = """def default_user_data_root() -> Path:
    \"\"\"Return an independent user-writable data root for frozen/portable builds.\"\"\"
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return (Path(base).expanduser() / "ProbeLab" / "data").resolve()
    xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return (Path(xdg).expanduser() / "probelab").resolve()"""
    new_data_root = """def default_user_data_root() -> Path:
    \"\"\"Return an independent user-writable data root for frozen/portable builds.\"\"\"
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return (Path(base).expanduser() / "ProbeLab" / "data").resolve()
    if sys.platform == "darwin":
        legacy = (Path.home() / ".local" / "share" / "probelab").resolve()
        if legacy.is_dir():
            return legacy
        return (Path.home() / "Library" / "Application Support" / "ProbeLab").resolve()
    xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return (Path(xdg).expanduser() / "probelab").resolve()"""
    if old_data_root in cfg_txt:
        cfg_txt = cfg_txt.replace(old_data_root, new_data_root, 1)
        cfg_py.write_text(cfg_txt, encoding="utf-8")
        changes.append("backend/app/config.py: macOS Application Support data root (legacy-preserving)")

    # 4. frontend/src/App.tsx & frontend/package.json
    app_tsx = stage_src / "frontend" / "src" / "App.tsx"
    app_txt = app_tsx.read_text(encoding="utf-8")
    new_app, n_app = re.subn(
        r"(const\s+\[appVersion,\s*setAppVersion\]\s*=\s*useState\(')([^']+)('\))",
        rf"\g<1>{version}\g<3>",
        app_txt,
        count=1,
    )
    if n_app != 1:
        raise RuntimeError("Failed to align appVersion in temporary copy of frontend/src/App.tsx")
    app_tsx.write_text(new_app, encoding="utf-8")

    fe_pkg = stage_src / "frontend" / "package.json"
    fe_pkg_obj = json.loads(fe_pkg.read_text(encoding="utf-8"))
    fe_pkg_obj["version"] = version
    fe_pkg.write_text(json.dumps(fe_pkg_obj, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    changes.append("frontend: App.tsx & package.json version aligned")

    return {"version": version, "changes": changes}


def _copy_whitelisted_resources(stage_src: Path, staging_resources: Path) -> dict[str, int]:
    fe_dist = stage_src / "frontend" / "dist"
    if not (fe_dist / "index.html").is_file():
        raise FileNotFoundError(f"Built frontend/dist/index.html missing at {fe_dist}")

    fe_dst = staging_resources / "frontend" / "dist"
    fe_count = 0
    for item in sorted(fe_dist.rglob("*")):
        if not item.is_file() or item.suffix.lower() == ".map":
            continue
        rel = item.relative_to(fe_dist)
        target = fe_dst / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, target)
        fe_count += 1

    skills_dst = staging_resources / "skills"
    skill_count = 0
    for slug in BUILTIN_SKILL_SLUGS:
        src_dir = stage_src / "skills" / slug
        if not (src_dir / "SKILL.md").is_file():
            raise FileNotFoundError(f"Built-in skill missing: {src_dir / 'SKILL.md'}")
        for item in sorted(src_dir.rglob("*")):
            if item.is_file() and not item.name.startswith("."):
                rel = item.relative_to(src_dir)
                target = skills_dst / slug / rel
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(item, target)
                skill_count += 1

    scripts_dst = staging_resources / "bundled_scripts"
    scripts_dst.mkdir(parents=True, exist_ok=True)
    for fname in BUNDLED_AGENT_SCRIPTS:
        src = stage_src / "backend" / "app" / "agents" / fname
        if not src.is_file():
            raise FileNotFoundError(f"Bundled agent script missing: {src}")
        shutil.copy2(src, scripts_dst / fname)

    sample_src = stage_src / "backend" / "app" / "sample_data"
    sample_count = 0
    if sample_src.is_dir():
        sample_dst = staging_resources / "sample_data"
        for item in sorted(sample_src.rglob("*")):
            if not item.is_file():
                continue
            rel = item.relative_to(sample_src)
            if any(part.startswith(".") or part == "__pycache__" for part in rel.parts):
                continue
            if item.suffix.lower() in (".pyc", ".pyo", ".map"):
                continue
            target = sample_dst / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(item, target)
            sample_count += 1

    return {
        "frontend_files": fe_count,
        "skill_files": skill_count,
        "bundled_scripts": len(BUNDLED_AGENT_SCRIPTS),
        "sample_data_files": sample_count,
    }


def _audit_tree(root_dir: Path) -> dict[str, Any]:
    violations: list[str] = []
    total_bytes = 0
    file_count = 0
    for item in sorted(root_dir.rglob("*")):
        if not item.is_file():
            continue
        rel = item.relative_to(root_dir).as_posix()
        rel_low = "/" + rel.lower()
        for tok in FORBIDDEN_PATH_TOKENS:
            if tok in rel_low:
                violations.append(f"Forbidden token '{tok}' matched: {rel}")
        if rel_low.endswith(".map"):
            violations.append(f"Forbidden sourcemap matched: {rel}")
        total_bytes += item.stat().st_size
        file_count += 1
    if violations:
        raise RuntimeError("Installer bundle whitelist audit failed:\n" + "\n".join(violations[:30]))
    return {"file_count": file_count, "total_bytes": total_bytes}


def _build_frontend(stage_src: Path) -> None:
    fe_dir = stage_src / "frontend"
    npm_bin = shutil.which("npm.cmd" if os.name == "nt" else "npm") or "npm"
    subprocess.run([npm_bin, "ci", "--no-audit", "--no-fund"], cwd=str(fe_dir), check=True)
    subprocess.run([npm_bin, "run", "build"], cwd=str(fe_dir), check=True)


def _configure_macos_plist(app_bundle: Path, version: str) -> None:
    plist_path = app_bundle / "Contents" / "Info.plist"
    with plist_path.open("rb") as fh:
        plist = plistlib.load(fh)
    plist.update(
        {
            "CFBundleName": "ProbeLab",
            "CFBundleDisplayName": "ProbeLab",
            "CFBundleIdentifier": "io.github.kyriejian.probelab",
            "CFBundleVersion": version,
            "CFBundleShortVersionString": version,
            "CFBundlePackageType": "APPL",
            "CFBundleExecutable": "ProbeLab",
            "CFBundleIconFile": "probelab.icns",
            "LSMinimumSystemVersion": "12.0",
            "NSHighResolutionCapable": True,
            "LSApplicationCategoryType": "public.app-category.education",
        }
    )
    with plist_path.open("wb") as fh:
        plistlib.dump(plist, fh)


def build_application(
    *,
    source_dir: Path,
    version: str,
    out_dir: Path,
    target_os: str = "auto",
    skip_frontend_build: bool = False,
) -> dict[str, Any]:
    t0 = time.perf_counter()
    target = _normalize_target_os(target_os)
    source_dir = source_dir.resolve()
    out_dir = out_dir.resolve()
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)

    work_dir = out_dir / "_work"
    stage_src = work_dir / "src"
    staging_res = work_dir / "resources"
    icons_dir = out_dir / "icons"
    pyi_dist = out_dir / "dist"
    pyi_work = work_dir / "pyi_work"
    pyi_spec = work_dir / "pyi_spec"
    pyi_cfg = work_dir / "pyi_cfg"
    for d in (work_dir, staging_res, icons_dir, pyi_dist, pyi_work, pyi_spec, pyi_cfg):
        d.mkdir(parents=True, exist_ok=True)

    _copy_clean_source(source_dir, stage_src)
    align_info = align_version_and_platform_compat(stage_src, version)

    if skip_frontend_build:
        # Allow local reuse of pre-built frontend/dist when explicitly requested
        src_dist = source_dir / "frontend" / "dist"
        if not (src_dist / "index.html").is_file():
            raise FileNotFoundError("--skip-frontend-build requested but source frontend/dist/index.html is missing.")
        shutil.copytree(src_dist, stage_src / "frontend" / "dist")
        src_nm = source_dir / "frontend" / "node_modules"
        if src_nm.is_dir() and not (stage_src / "frontend" / "node_modules").exists():
            # Read-only reference for license collection only
            fe_license_dir = source_dir / "frontend"
        else:
            fe_license_dir = stage_src / "frontend"
    else:
        _build_frontend(stage_src)
        fe_license_dir = stage_src / "frontend"

    res_counts = _copy_whitelisted_resources(stage_src, staging_res)
    icon_paths = make_icons.generate_icons(icons_dir)

    backend_dir = stage_src / "backend"
    add_sep = os.pathsep  # ';' on Windows, ':' on macOS/Linux
    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--name",
        "ProbeLab",
        "--paths",
        str(backend_dir),
        "--distpath",
        str(pyi_dist),
        "--workpath",
        str(pyi_work),
        "--specpath",
        str(pyi_spec),
        "--add-data",
        f"{staging_res / 'frontend' / 'dist'}{add_sep}frontend/dist",
        "--add-data",
        f"{staging_res / 'skills'}{add_sep}skills",
        "--add-data",
        f"{staging_res / 'bundled_scripts'}{add_sep}bundled_scripts",
        "--collect-data",
        "certifi",
        "--collect-data",
        "docx",
        "--collect-data",
        "pptx",
    ]
    if res_counts.get("sample_data_files", 0) > 0 and (staging_res / "sample_data").is_dir():
        cmd.extend(["--add-data", f"{staging_res / 'sample_data'}{add_sep}sample_data"])
    if target == "macos":
        cmd.extend(["--windowed", "--icon", str(icon_paths["icns"])])
    elif target == "windows":
        cmd.extend(["--console", "--icon", str(icon_paths["ico"])])
    else:
        cmd.append("--console")

    for mod in HIDDEN_IMPORTS:
        cmd.extend(["--hidden-import", mod])
    for mod in EXCLUDED_MODULES:
        cmd.extend(["--exclude-module", mod])
    cmd.append(str(backend_dir / "launch.py"))

    env = os.environ.copy()
    env["PYINSTALLER_CONFIG_DIR"] = str(pyi_cfg)
    env["PYTHONUTF8"] = "1"
    subprocess.run(cmd, cwd=str(backend_dir), env=env, check=True)

    # Assemble legal notices & reproducible upstream third-party license bundle
    if target == "macos":
        app_bundle = pyi_dist / "ProbeLab.app"
        if not app_bundle.is_dir():
            raise RuntimeError(f"Expected macOS .app bundle not found at {app_bundle}")
        _configure_macos_plist(app_bundle, version)
        res_dir = app_bundle / "Contents" / "Resources"
        res_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(icon_paths["icns"], res_dir / "probelab.icns")
        shutil.copy2(stage_src / "LICENSE", res_dir / "LICENSE")
        shutil.copy2(stage_src / "THIRD_PARTY_NOTICES.md", res_dir / "THIRD_PARTY_NOTICES.md")
        lic_summary = collect_licenses.collect_cross_platform_licenses(
            res_dir / "THIRD_PARTY_LICENSES",
            frontend_dir=fe_license_dir,
        )
        bundle_root = app_bundle
        binary_path = app_bundle / "Contents" / "MacOS" / "ProbeLab"
    else:
        bundle_root = pyi_dist / "ProbeLab"
        if not bundle_root.is_dir():
            raise RuntimeError(f"Expected onedir output missing at {bundle_root}")
        shutil.copy2(stage_src / "LICENSE", bundle_root / "LICENSE")
        shutil.copy2(stage_src / "THIRD_PARTY_NOTICES.md", bundle_root / "THIRD_PARTY_NOTICES.md")
        lic_summary = collect_licenses.collect_cross_platform_licenses(
            bundle_root / "THIRD_PARTY_LICENSES",
            frontend_dir=fe_license_dir,
        )
        binary_path = bundle_root / ("ProbeLab.exe" if target == "windows" else "ProbeLab")

    if not binary_path.is_file():
        raise RuntimeError(f"Expected built executable missing: {binary_path}")

    # Prune any stray __pycache__/pytest dirs inside bundle
    for bad in ("pytest", "_pytest", "pluggy", "iniconfig", "pygments", "__pycache__"):
        for hit in list(bundle_root.rglob(bad)):
            if hit.is_dir():
                shutil.rmtree(hit, ignore_errors=True)

    audit = _audit_tree(bundle_root)
    manifest = {
        "product": "ProbeLab",
        "version": version,
        "target_os": target,
        "arch": platform.machine(),
        "bundle_root": str(bundle_root),
        "binary_path": str(binary_path),
        "icons": {k: str(v) for k, v in icon_paths.items()},
        "alignment": align_info,
        "resources": res_counts,
        "third_party_licenses": lic_summary,
        "audit": audit,
        "elapsed_seconds": round(time.perf_counter() - t0, 2),
    }
    (out_dir / "build_manifest.json").write_text(
        json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
    )
    shutil.rmtree(work_dir, ignore_errors=True)
    return manifest


def main() -> int:
    ap = argparse.ArgumentParser(description="Build cross-platform ProbeLab PyInstaller bundle.")
    ap.add_argument("--source-dir", required=True, help="Clean source tree checkout (e.g. pinned v1.0.0 commit).")
    ap.add_argument("--version", default="1.0.0", help="Release version to align inside temp build copy.")
    ap.add_argument("--out-dir", required=True, help="Output build directory.")
    ap.add_argument("--platform", default="auto", choices=("auto", "windows", "macos", "linux"))
    ap.add_argument("--skip-frontend-build", action="store_true", help="Reuse pre-built frontend/dist if present.")
    args = ap.parse_args()
    manifest = build_application(
        source_dir=Path(args.source_dir),
        version=args.version.strip(),
        out_dir=Path(args.out_dir),
        target_os=args.platform,
        skip_frontend_build=args.skip_frontend_build,
    )
    print(json.dumps(manifest, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
