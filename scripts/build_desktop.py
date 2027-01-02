"""Cross-platform native desktop packager for ProbeLab (Electron + embedded PyInstaller backend).

Builds a true standalone desktop application with zero system Python / Node.js requirement:
- Operates ONLY on a clean temporary copy of `--source-dir` (never mutates tracked source files).
- Reuses `scripts/installers/` helpers for icons, license collection, version alignment, and bundle audit.
- Bundles the FastAPI backend as an isolated PyInstaller `--onedir` binary (`probelab-backend(.exe)`)
  inside `desktop/stage/backend-bin/`, clean `frontend/dist` (no sourcemaps) inside
  `desktop/stage/frontend-dist/`, and legal notices inside `desktop/stage/legal/`.
- Packages native installers via `electron-builder` without mutating `desktop/package.json`:
  * Windows x64: `ProbeLab-<ver>-Windows-x64-Setup.exe` (+ optional `Portable.exe`)
  * macOS arm64 / x64: `ProbeLab-<ver>-macOS-<arch>.dmg`
  * Linux x64: `ProbeLab-<ver>-Linux-x64.AppImage`, `ProbeLab-<ver>-Linux-amd64.deb`,
    `ProbeLab-<ver>-Linux-x86_64.rpm`
- Supports `--self-sign` (Windows local test certificate only, explicitly labeled `self_signed_test`),
  honest `signing_status` recording in `build-manifest.json`, `.sha256` / `SHA256SUMS.txt` generation,
  and `--smoke` end-to-end verification of the packaged desktop executable.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
INSTALLERS_DIR = SCRIPT_DIR / "installers"
if str(INSTALLERS_DIR) not in sys.path:
    sys.path.insert(0, str(INSTALLERS_DIR))

import build_app  # noqa: E402
import make_icons  # noqa: E402


def _normalize_os(raw: str) -> str:
    if raw and raw != "auto":
        return raw.lower()
    sys_name = platform.system().lower()
    if sys_name.startswith("win"):
        return "windows"
    if sys_name == "darwin":
        return "macos"
    return "linux"


def _normalize_arch(raw: str) -> str:
    if raw and raw != "auto":
        v = raw.lower()
        if v in ("amd64", "x86_64", "x64"):
            return "x64"
        if v in ("aarch64", "arm64"):
            return "arm64"
        return v
    m = platform.machine().lower()
    if m in ("amd64", "x86_64", "x64"):
        return "x64"
    if m in ("aarch64", "arm64"):
        return "arm64"
    return m


def _read_default_version(source_dir: Path) -> str:
    pkg = json.loads((source_dir / "desktop" / "package.json").read_text(encoding="utf-8"))
    return str(pkg.get("version") or "0.0.0").strip()


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _audit_stage_tree(root_dir: Path) -> dict[str, Any]:
    """Audit staged desktop resources against forbidden files/tokens."""
    violations: list[str] = []
    total_bytes = 0
    file_count = 0
    for item in sorted(root_dir.rglob("*")):
        if not item.is_file():
            continue
        rel = item.relative_to(root_dir).as_posix()
        rel_low = "/" + rel.lower()
        for tok in build_app.FORBIDDEN_PATH_TOKENS:
            if tok in rel_low:
                violations.append(f"Forbidden token '{tok}' matched: {rel}")
        if rel_low.endswith(".map"):
            violations.append(f"Forbidden sourcemap matched: {rel}")
        total_bytes += item.stat().st_size
        file_count += 1
    if violations:
        raise RuntimeError("Desktop staging whitelist audit failed:\n" + "\n".join(violations[:30]))
    return {"file_count": file_count, "total_bytes": total_bytes}


def _copy_clean_frontend_dist(src_dist: Path, dst_dist: Path) -> int:
    if not (src_dist / "index.html").is_file():
        raise FileNotFoundError(f"frontend/dist/index.html missing at {src_dist}")
    if dst_dist.exists():
        shutil.rmtree(dst_dist)
    dst_dist.mkdir(parents=True, exist_ok=True)
    count = 0
    for item in sorted(src_dist.rglob("*")):
        if not item.is_file() or item.suffix.lower() == ".map":
            continue
        rel = item.relative_to(src_dist)
        target = dst_dist / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, target)
        count += 1
    return count


BACKEND_SCAN_PACKAGES = (
    "agents",
    "files",
    "media",
    "presentation",
    "skills",
    "sse",
    "terminal",
)


def _is_link_or_junction(path: Path) -> bool:
    if path.is_symlink():
        return True
    is_junction = getattr(os.path, "isjunction", None)
    if callable(is_junction):
        try:
            if is_junction(str(path)):
                return True
        except OSError:
            pass
    if os.name == "nt":
        try:
            st = os.lstat(path)
            return bool(getattr(st, "st_file_attributes", 0) & 0x0400)  # FILE_ATTRIBUTE_REPARSE_POINT
        except OSError:
            return False
    return False


def _safe_remove_dir(path: Path) -> None:
    """Remove a directory tree without traversing into symlinks or Windows junctions."""
    if not path.exists() and not _is_link_or_junction(path):
        return
    if _is_link_or_junction(path):
        try:
            if os.name == "nt" and path.is_dir():
                os.rmdir(path)
            else:
                path.unlink()
        except OSError:
            pass
        return
    # Unlink nested links/junctions before shutil.rmtree so target contents are never touched
    for root, dirs, files in os.walk(path, topdown=True):
        root_p = Path(root)
        for d in list(dirs):
            dp = root_p / d
            if _is_link_or_junction(dp):
                try:
                    if os.name == "nt":
                        os.rmdir(dp)
                    else:
                        dp.unlink()
                except OSError:
                    pass
                dirs.remove(d)
        for f in files:
            fp = root_p / f
            if _is_link_or_junction(fp):
                try:
                    fp.unlink()
                except OSError:
                    pass
    shutil.rmtree(path, ignore_errors=True)


def _link_directory_readonly(src: Path, dst: Path) -> None:
    if dst.exists() or _is_link_or_junction(dst):
        _safe_remove_dir(dst)
    if os.name == "nt":
        subprocess.run(
            ["cmd", "/c", "mklink", "/J", str(dst), str(src)],
            check=True,
            capture_output=True,
            text=True,
        )
    else:
        os.symlink(str(src), str(dst), target_is_directory=True)


def prepare_desktop_workspace(
    source_dir: Path,
    work_dir: Path,
    *,
    reuse_node_modules: bool = True,
) -> Path:
    """Create an isolated desktop build workspace under `work_dir/desktop` without mutating `source_dir`."""
    src_root = source_dir.resolve()
    src_desktop = (src_root / "desktop").resolve()
    work_root = work_dir.resolve()
    if work_root == src_root or work_root == src_desktop or src_desktop in work_root.parents:
        raise ValueError(
            f"Build work_dir ({work_root}) must not reside inside source desktop directory ({src_desktop})."
        )
    if not src_desktop.is_dir():
        raise FileNotFoundError(f"Desktop source directory missing: {src_desktop}")

    dst_desktop = work_root / "desktop"
    if dst_desktop.exists() or _is_link_or_junction(dst_desktop):
        _safe_remove_dir(dst_desktop)

    skip_names = {"node_modules", "stage", "build", "dist", "dist-electron", ".git", "__pycache__", ".pytest_cache"}

    def _ignore(_dir: str, names: list[str]) -> set[str]:
        return {n for n in names if n in skip_names or n.endswith((".pyc", ".pyo", ".log"))}

    shutil.copytree(src_desktop, dst_desktop, ignore=_ignore)

    src_nm = src_desktop / "node_modules"
    if reuse_node_modules and src_nm.is_dir():
        _link_directory_readonly(src_nm, dst_desktop / "node_modules")

    return dst_desktop


def _discover_backend_hidden_imports(
    backend_dir: Path,
    packages: tuple[str, ...] = BACKEND_SCAN_PACKAGES,
) -> list[str]:
    """Recursively discover non-private Python modules across backend subpackages."""
    discovered: set[str] = set()
    app_dir = backend_dir / "app"
    for pkg in packages:
        pkg_dir = app_dir / pkg
        if not pkg_dir.is_dir():
            continue
        for py in pkg_dir.rglob("*.py"):
            rel = py.relative_to(backend_dir)
            parts = list(rel.with_suffix("").parts)
            if any(part.startswith("_") for part in parts):
                continue
            discovered.add(".".join(parts))
    return sorted(discovered)


def _discover_agent_hidden_imports(backend_dir: Path) -> list[str]:
    """Backward-compatible wrapper returning all discovered backend subpackage hidden imports."""
    return _discover_backend_hidden_imports(backend_dir)


def _stage_sample_data(backend_dir: Path, staging_res: Path) -> tuple[Path | None, int]:
    """Copy whitelisted built-in `backend/app/sample_data` assets into staging resources if present."""
    src = backend_dir / "app" / "sample_data"
    if not src.is_dir():
        return None, 0
    dst = staging_res / "sample_data"
    if dst.exists():
        shutil.rmtree(dst)
    count = 0
    for item in sorted(src.rglob("*")):
        if not item.is_file():
            continue
        rel = item.relative_to(src)
        if any(part.startswith(".") or part == "__pycache__" for part in rel.parts):
            continue
        if item.suffix.lower() in (".pyc", ".pyo", ".map"):
            continue
        target = dst / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(item, target)
        count += 1
    if count == 0:
        return None, 0
    return dst, count


def _collect_add_data_entries(
    *,
    backend_dir: Path,
    skills_dst: Path,
    scripts_dst: Path,
    staging_res: Path,
    add_sep: str = os.pathsep,
) -> tuple[list[str], int]:
    entries = [
        f"{skills_dst}{add_sep}skills",
        f"{scripts_dst}{add_sep}bundled_scripts",
    ]
    sample_dst, sample_count = _stage_sample_data(backend_dir, staging_res)
    if sample_dst is not None:
        entries.append(f"{sample_dst}{add_sep}sample_data")
    return entries, sample_count


def _stage_icons(icons_dir: Path, desktop_build_dir: Path) -> dict[str, Path]:
    paths = make_icons.generate_icons(icons_dir)
    if desktop_build_dir.exists():
        shutil.rmtree(desktop_build_dir)
    desktop_build_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(paths["ico"], desktop_build_dir / "icon.ico")
    shutil.copy2(paths["icns"], desktop_build_dir / "icon.icns")
    shutil.copy2(paths["png_512"], desktop_build_dir / "icon.png")
    return {
        "ico": desktop_build_dir / "icon.ico",
        "icns": desktop_build_dir / "icon.icns",
        "png": desktop_build_dir / "icon.png",
    }


def _build_embedded_backend(
    *,
    stage_src: Path,
    work_dir: Path,
    backend_stage_dir: Path,
    target_os: str,
    icon_paths: dict[str, Path],
    py_exe: str,
) -> dict[str, Any]:
    """Build PyInstaller `--onedir --name probelab-backend` and place its contents in `backend_stage_dir`."""
    staging_res = work_dir / "pyi_resources"
    pyi_dist = work_dir / "pyi_dist"
    pyi_work = work_dir / "pyi_work"
    pyi_spec = work_dir / "pyi_spec"
    pyi_cfg = work_dir / "pyi_cfg"
    for d in (staging_res, pyi_dist, pyi_work, pyi_spec, pyi_cfg):
        d.mkdir(parents=True, exist_ok=True)

    # Copy built-in skills & bundled agent scripts (frontend-dist is mounted via extraResources)
    skills_dst = staging_res / "skills"
    skill_count = 0
    for slug in build_app.BUILTIN_SKILL_SLUGS:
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

    scripts_dst = staging_res / "bundled_scripts"
    scripts_dst.mkdir(parents=True, exist_ok=True)
    for fname in build_app.BUNDLED_AGENT_SCRIPTS:
        src = stage_src / "backend" / "app" / "agents" / fname
        if not src.is_file():
            raise FileNotFoundError(f"Bundled agent script missing: {src}")
        shutil.copy2(src, scripts_dst / fname)

    backend_dir = stage_src / "backend"
    add_sep = os.pathsep
    hidden = list(dict.fromkeys([*build_app.HIDDEN_IMPORTS, *_discover_backend_hidden_imports(backend_dir)]))
    add_data_entries, sample_data_files = _collect_add_data_entries(
        backend_dir=backend_dir,
        skills_dst=skills_dst,
        scripts_dst=scripts_dst,
        staging_res=staging_res,
        add_sep=add_sep,
    )

    cmd = [
        py_exe,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onedir",
        "--name",
        "probelab-backend",
        "--paths",
        str(backend_dir),
        "--distpath",
        str(pyi_dist),
        "--workpath",
        str(pyi_work),
        "--specpath",
        str(pyi_spec),
        "--collect-data",
        "certifi",
        "--collect-data",
        "docx",
        "--collect-data",
        "pptx",
    ]
    for entry in add_data_entries:
        cmd.extend(["--add-data", entry])
    if target_os == "windows":
        cmd.extend(["--noconsole", "--icon", str(icon_paths["ico"])])
    else:
        # Both macOS and Linux embed probelab-backend as a headless child process;
        # avoid --windowed on macOS so it does not generate an extra .app / Dock icon.
        cmd.append("--console")

    for mod in hidden:
        cmd.extend(["--hidden-import", mod])
    for mod in build_app.EXCLUDED_MODULES:
        cmd.extend(["--exclude-module", mod])
    cmd.append(str(backend_dir / "launch.py"))

    env = os.environ.copy()
    env["PYINSTALLER_CONFIG_DIR"] = str(pyi_cfg)
    env["PYTHONUTF8"] = "1"
    print(f"[build_desktop] Running PyInstaller with {py_exe} ...")
    subprocess.run(cmd, cwd=str(backend_dir), env=env, check=True)

    built_dir = pyi_dist / "probelab-backend"
    if not built_dir.is_dir():
        raise RuntimeError(f"PyInstaller output directory missing: {built_dir}")

    if backend_stage_dir.exists():
        shutil.rmtree(backend_stage_dir)
    shutil.copytree(built_dir, backend_stage_dir, symlinks=True)

    for bad in ("pytest", "_pytest", "pluggy", "iniconfig", "pygments", "__pycache__"):
        for hit in list(backend_stage_dir.rglob(bad)):
            if hit.is_dir():
                shutil.rmtree(hit, ignore_errors=True)

    bin_name = "probelab-backend.exe" if target_os == "windows" else "probelab-backend"
    bin_path = backend_stage_dir / bin_name
    if not bin_path.is_file():
        raise RuntimeError(f"Expected embedded backend executable missing: {bin_path}")
    if target_os != "windows":
        os.chmod(bin_path, 0o755)

    return {
        "binary": str(bin_path),
        "skill_files": skill_count,
        "bundled_scripts": len(build_app.BUNDLED_AGENT_SCRIPTS),
        "sample_data_files": sample_data_files,
        "hidden_imports_count": len(hidden),
    }


def _stage_legal(*, stage_src: Path, legal_stage_dir: Path, fe_license_dir: Path, py_exe: str) -> dict[str, Any]:
    if legal_stage_dir.exists():
        shutil.rmtree(legal_stage_dir)
    legal_stage_dir.mkdir(parents=True, exist_ok=True)
    shutil.copy2(stage_src / "LICENSE", legal_stage_dir / "LICENSE")
    shutil.copy2(stage_src / "THIRD_PARTY_NOTICES.md", legal_stage_dir / "THIRD_PARTY_NOTICES.md")
    lic_out = legal_stage_dir / "THIRD_PARTY_LICENSES"
    res = subprocess.run(
        [
            py_exe,
            str(INSTALLERS_DIR / "collect_licenses.py"),
            "--frontend-dir",
            str(fe_license_dir),
            "--out-dir",
            str(lic_out),
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        check=True,
    )
    try:
        return json.loads(res.stdout)
    except ValueError:
        return {"raw": res.stdout.strip()}


def _find_signtool() -> str | None:
    found = shutil.which("signtool")
    if found:
        return found
    for root_env in ("ProgramFiles(x86)", "ProgramFiles"):
        base = os.environ.get(root_env)
        if not base:
            continue
        kits = Path(base) / "Windows Kits" / "10" / "bin"
        if not kits.is_dir():
            continue
        candidates = sorted(kits.glob("*/x64/signtool.exe"), reverse=True)
        if candidates:
            return str(candidates[0])
    return None


def _self_sign_windows_artifacts(
    artifacts: list[Path],
    out_dir: Path,
    *,
    use_timestamp: bool = True,
    allow_timestamp_fallback: bool = True,
) -> dict[str, Any]:
    """Sign Windows installers with a temporary self-signed TEST cert (never claimed official).

    When `use_timestamp` is True and the RFC 3161 timestamp server is unreachable (offline build),
    safely falls back to signing without a timestamp when `allow_timestamp_fallback` is True.
    """
    signtool = _find_signtool()
    if not signtool:
        raise RuntimeError(
            "Requested --self-sign, but signtool.exe was not found on PATH or in Windows Kits SDK. "
            "Install Windows 10/11 SDK or omit --self-sign."
        )
    cer_path = out_dir / "ProbeLab-SelfSigned-TestCert.cer"
    pfx_path = out_dir / "_tmp_selfsign.pfx"
    ps_create = (
        "$ErrorActionPreference='Stop';"
        "$cert = New-SelfSignedCertificate -Type CodeSigningCert "
        "-Subject 'CN=ProbeLab Local Test Certificate (NOT FOR PRODUCTION)' "
        "-CertStoreLocation 'Cert:\\CurrentUser\\My' -NotAfter (Get-Date).AddYears(1);"
        f"Export-Certificate -Cert $cert -FilePath '{cer_path}' | Out-Null;"
        "$pwd = ConvertTo-SecureString -String 'probelab-temp-test' -Force -AsPlainText;"
        f"Export-PfxCertificate -Cert $cert -FilePath '{pfx_path}' -Password $pwd | Out-Null;"
        "Write-Output $cert.Thumbprint"
    )
    thumb = ""
    timestamped = False
    timestamp_fallback = False
    try:
        proc = subprocess.run(
            ["powershell", "-NoProfile", "-Command", ps_create],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=True,
        )
        thumb = proc.stdout.strip().splitlines()[-1].strip()
        for exe in artifacts:
            if exe.suffix.lower() != ".exe":
                continue
            base_cmd = [
                signtool,
                "sign",
                "/f",
                str(pfx_path),
                "/p",
                "probelab-temp-test",
                "/fd",
                "sha256",
            ]
            if use_timestamp and not timestamp_fallback:
                ts_cmd = [*base_cmd, "/tr", "http://timestamp.digicert.com", "/td", "sha256", str(exe)]
                try:
                    subprocess.run(ts_cmd, check=True)
                    timestamped = True
                except subprocess.CalledProcessError as exc:
                    if not allow_timestamp_fallback:
                        raise
                    print(
                        f"[build_desktop] WARN: timestamp signing failed ({exc}); "
                        f"retrying offline without RFC 3161 timestamp for {exe.name}."
                    )
                    subprocess.run([*base_cmd, str(exe)], check=True)
                    timestamped = False
                    timestamp_fallback = True
            else:
                subprocess.run([*base_cmd, str(exe)], check=True)

        detail = "Signed locally with a self-signed TEST certificate (not trusted by Windows SmartScreen by default)."
        if not use_timestamp:
            detail += " Timestamp skipped (--no-timestamp)."
        elif timestamp_fallback:
            detail += " Timestamp server unreachable; signed offline without timestamp."
        return {
            "signing_status": "self_signed_test",
            "detail": detail,
            "public_cert": cer_path.name,
            "thumbprint": thumb,
            "timestamped": timestamped,
            "timestamp_fallback": timestamp_fallback,
        }
    finally:
        if pfx_path.exists():
            pfx_path.unlink(missing_ok=True)
        if thumb:
            subprocess.run(
                [
                    "powershell",
                    "-NoProfile",
                    "-Command",
                    f"Get-Item 'Cert:\\CurrentUser\\My\\{thumb}' -ErrorAction SilentlyContinue | Remove-Item -Force",
                ],
                capture_output=True,
            )


def _normalize_linux_filenames(out_dir: Path, version: str) -> list[Path]:
    renames = {
        f"ProbeLab-{version}-Linux-x86_64.AppImage": f"ProbeLab-{version}-Linux-x64.AppImage",
        f"ProbeLab-{version}-Linux-x64.deb": f"ProbeLab-{version}-Linux-amd64.deb",
        f"ProbeLab-{version}-Linux-x64.rpm": f"ProbeLab-{version}-Linux-x86_64.rpm",
    }
    for src_name, dst_name in renames.items():
        src = out_dir / src_name
        dst = out_dir / dst_name
        if src.is_file():
            if dst.exists():
                dst.unlink()
            src.rename(dst)
            for sidecar in (out_dir / f"{src_name}.blockmap",):
                if sidecar.exists():
                    sidecar.unlink()
    return _collect_installer_files(out_dir)


def _collect_installer_files(out_dir: Path) -> list[Path]:
    exts = (".exe", ".dmg", ".appimage", ".deb", ".rpm")
    return sorted(
        p for p in out_dir.iterdir()
        if p.is_file() and p.suffix.lower() in exts and not p.name.startswith(".")
    )


def _ensure_desktop_node_modules(desktop_dir: Path) -> None:
    eb_bin = desktop_dir / "node_modules" / ".bin" / ("electron-builder.cmd" if os.name == "nt" else "electron-builder")
    if eb_bin.is_file():
        return
    npm_bin = shutil.which("npm.cmd" if os.name == "nt" else "npm") or "npm"
    lock = desktop_dir / "package-lock.json"
    cmd = [npm_bin, "ci" if lock.is_file() else "install", "--no-audit", "--no-fund"]
    print(f"[build_desktop] Installing desktop dependencies: {' '.join(cmd)}")
    subprocess.run(cmd, cwd=str(desktop_dir), check=True)


def _detect_signing_status(target_os: str, self_signed: bool) -> tuple[str, str]:
    if target_os == "windows":
        if os.environ.get("CSC_LINK") or os.environ.get("WIN_CSC_LINK"):
            return ("official_signed", "Authenticode certificate supplied via CSC_LINK / WIN_CSC_LINK.")
        if self_signed:
            return ("self_signed_test", "Self-signed test certificate (not trusted by SmartScreen).")
        return ("unsigned", "No Windows Authenticode certificate configured; verify SHA-256 before running.")
    if target_os == "macos":
        has_dev = bool(os.environ.get("CSC_LINK") or os.environ.get("MAC_CSC_LINK"))
        has_not = bool(
            os.environ.get("APPLE_ID")
            and os.environ.get("APPLE_APP_SPECIFIC_PASSWORD")
            and os.environ.get("APPLE_TEAM_ID")
        )
        if has_dev and has_not:
            return ("official_notarized", "Developer ID signed and notarization credentials supplied.")
        if has_dev:
            return ("official_signed", "Developer ID signed; Apple notarization credentials not set.")
        return ("adhoc_macos", "Local ad-hoc codesign only (not Apple Developer ID signed or notarized).")
    return ("unsigned", "Linux installers are unsigned; optional GPG signature applies to SHA256SUMS.txt.")


def _run_electron_builder(
    *,
    desktop_dir: Path,
    out_dir: Path,
    version: str,
    target_os: str,
    target_arch: str,
    nsis_only: bool,
    portable_only: bool,
) -> None:
    eb_bin = desktop_dir / "node_modules" / ".bin" / ("electron-builder.cmd" if os.name == "nt" else "electron-builder")
    if not eb_bin.is_file():
        raise FileNotFoundError(f"electron-builder binary missing at {eb_bin}")

    cmd = [
        str(eb_bin),
        "--publish",
        "never",
        f"-c.extraMetadata.version={version}",
        f"-c.directories.output={out_dir}",
    ]
    if target_os == "windows":
        targets = ["nsis"] if nsis_only else ["portable"] if portable_only else ["nsis", "portable"]
        cmd.extend(["--win", *targets, f"--{target_arch}"])
    elif target_os == "macos":
        cmd.extend(["--mac", "dmg", f"--{target_arch}"])
    else:
        cmd.extend(["--linux", "AppImage", "deb", "rpm", f"--{target_arch}"])

    env = os.environ.copy()
    has_cert = bool(env.get("CSC_LINK") or env.get("WIN_CSC_LINK") or env.get("MAC_CSC_LINK"))
    if not has_cert:
        env["CSC_IDENTITY_AUTO_DISCOVERY"] = "false"
    # Mirror platform-specific cert vars into electron-builder's canonical CSC_* vars when present
    if target_os == "windows" and env.get("WIN_CSC_LINK") and not env.get("CSC_LINK"):
        env["CSC_LINK"] = env["WIN_CSC_LINK"]
        if env.get("WIN_CSC_KEY_PASSWORD"):
            env["CSC_KEY_PASSWORD"] = env["WIN_CSC_KEY_PASSWORD"]
    if target_os == "macos" and env.get("MAC_CSC_LINK") and not env.get("CSC_LINK"):
        env["CSC_LINK"] = env["MAC_CSC_LINK"]
        if env.get("MAC_CSC_KEY_PASSWORD"):
            env["CSC_KEY_PASSWORD"] = env["MAC_CSC_KEY_PASSWORD"]

    print(f"[build_desktop] Running electron-builder: {' '.join(cmd)}")
    subprocess.run(cmd, cwd=str(desktop_dir), env=env, check=True)


def _find_unpacked_executable(out_dir: Path, target_os: str, target_arch: str) -> Path:
    if target_os == "windows":
        candidates = [
            out_dir / "win-unpacked" / "ProbeLab.exe",
            out_dir / f"win-{target_arch}-unpacked" / "ProbeLab.exe",
        ]
    elif target_os == "macos":
        candidates = [
            out_dir / f"mac-{target_arch}" / "ProbeLab.app" / "Contents" / "MacOS" / "ProbeLab",
            out_dir / "mac" / "ProbeLab.app" / "Contents" / "MacOS" / "ProbeLab",
        ]
    else:
        candidates = [
            out_dir / "linux-unpacked" / "probelab",
            out_dir / "linux-unpacked" / "probelab-desktop",
            out_dir / "linux-unpacked" / "ProbeLab",
        ]
    for c in candidates:
        if c.is_file():
            return c
    raise FileNotFoundError(f"Unpacked desktop executable not found under {out_dir}: {[str(c) for c in candidates]}")


def _is_pid_alive(pid: int) -> bool:
    if pid <= 0:
        return False
    if os.name == "nt":
        proc = subprocess.run(
            ["tasklist", "/FI", f"PID eq {pid}", "/FO", "CSV", "/NH"],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        return str(pid) in proc.stdout and "INFO:" not in proc.stdout
    try:
        os.kill(pid, 0)
    except OSError:
        return False
    # On POSIX, os.kill(pid, 0) succeeds for unreaped zombie (<defunct>) processes.
    try:
        ps = subprocess.run(
            ["ps", "-o", "stat=", "-p", str(pid)],
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
        )
        stat = ps.stdout.strip()
        if not stat or stat.startswith("Z"):
            return False
    except OSError:
        pass
    return True


def _clean_isolated_env(data_dir: Path) -> dict[str, str]:
    """Strip dev Python/venv hints so smoke verifies 100% standalone packaged execution."""
    env = os.environ.copy()
    for key in ("VIRTUAL_ENV", "PYTHONPATH", "PYTHONHOME", "PROBELAB_PYTHON", "DEEPLAB_PYTHON", "PROBELAB_PORT", "DEEPLAB_PORT"):
        env.pop(key, None)
    # Remove any .venv entries from PATH
    path_sep = os.pathsep
    kept = [p for p in env.get("PATH", "").split(path_sep) if ".venv" not in p.lower()]
    env["PATH"] = path_sep.join(kept)
    env["PROBELAB_DATA_DIR"] = str(data_dir)
    env["DEEPLAB_DATA_DIR"] = str(data_dir)
    return env


def run_desktop_smoke(
    *,
    executable: Path,
    expected_version: str,
    target_os: str,
    target_arch: str,
    out_dir: Path,
    timeout_seconds: int = 75,
) -> dict[str, Any]:
    """Launch unpacked desktop executable in a clean temp data dir, verify embedded backend & clean exit."""
    executable = executable.resolve()
    if not executable.is_file():
        raise FileNotFoundError(f"Desktop executable missing: {executable}")

    smoke_root = Path(tempfile.mkdtemp(prefix="probelab-desktop-smoke-"))
    data_dir = smoke_root / "data"
    runtime_file = data_dir / "desktop-runtime.json"
    stdio_log = smoke_root / "electron-stdio.log"
    env = _clean_isolated_env(data_dir)
    cmd = [str(executable)]
    extra_args = (os.environ.get("PROBELAB_SMOKE_ELECTRON_ARGS") or "").strip()
    if extra_args:
        cmd.extend(extra_args.split())

    def _read_diag_tails() -> str:
        parts: list[str] = []
        desktop_log = data_dir / "desktop-logs" / "probelab-desktop.log"
        for label, fp in (("probelab-desktop.log", desktop_log), ("electron-stdio.log", stdio_log)):
            if fp.is_file():
                lines = fp.read_text(encoding="utf-8", errors="replace").splitlines()
                tail = "\n".join(lines[-60:]) if lines else "(empty)"
                parts.append(f"--- {label} (last {min(60, len(lines))} lines) ---\n{tail}")
            else:
                parts.append(f"--- {label} ---\n(not found)")
        return "\n".join(parts)

    print(f"[smoke] Launching standalone desktop app: {' '.join(cmd)}")
    stdio_fh = stdio_log.open("w", encoding="utf-8", errors="replace")
    proc = subprocess.Popen(
        cmd,
        env=env,
        cwd=str(executable.parent),
        stdout=stdio_fh,
        stderr=subprocess.STDOUT,
    )
    state: dict[str, Any] = {}
    health: dict[str, Any] = {}
    frontend_ok = False
    backend_pid = 0
    app_pid = proc.pid
    clean_exit = False

    try:
        deadline = time.monotonic() + timeout_seconds
        while time.monotonic() < deadline:
            if runtime_file.is_file():
                try:
                    state = json.loads(runtime_file.read_text(encoding="utf-8"))
                except ValueError:
                    state = {}
                if state.get("status") == "error":
                    raise RuntimeError(
                        f"Desktop app reported backend boot error: {state.get('error')}\n{_read_diag_tails()}"
                    )
                if state.get("status") == "ready" and state.get("url"):
                    break
            if proc.poll() is not None and not runtime_file.is_file():
                raise RuntimeError(f"Desktop app exited early with code {proc.returncode}\n{_read_diag_tails()}")
            time.sleep(0.5)

        if state.get("status") != "ready" or not state.get("url"):
            raise RuntimeError(
                f"Timed out waiting for desktop-runtime.json ready state.\n{_read_diag_tails()}"
            )

        url = str(state["url"]).rstrip("/")
        app_pid = int(state.get("app_pid") or proc.pid)
        backend_pid = int(state.get("backend_pid") or 0)
        if not state.get("packaged"):
            raise RuntimeError(f"Expected packaged=true in desktop-runtime.json, got: {state}")
        if not _is_pid_alive(backend_pid):
            raise RuntimeError(f"Embedded backend PID {backend_pid} is not alive.")

        with urllib.request.urlopen(f"{url}/api/health", timeout=10) as resp:
            if resp.status != 200:
                raise RuntimeError(f"/api/health returned HTTP {resp.status}")
            health = json.loads(resp.read().decode("utf-8"))
        if not health.get("ok") or health.get("app") != "probelab":
            raise RuntimeError(f"Unexpected /api/health payload: {health}")
        if not health.get("frozen"):
            raise RuntimeError(f"Expected frozen=true in embedded backend /api/health, got: {health}")
        if expected_version and health.get("version") != expected_version:
            raise RuntimeError(f"Version mismatch: expected {expected_version}, got {health.get('version')}")

        with urllib.request.urlopen(f"{url}/", timeout=10) as resp:
            body = resp.read().decode("utf-8", errors="replace")
            frontend_ok = resp.status == 200 and "<html" in body.lower() and "probelab" in body.lower()
        if not frontend_ok:
            raise RuntimeError("Frontend index.html check failed or missing ProbeLab marker.")

        # Request graceful shutdown so Electron's before-quit cleans up the embedded backend tree
        if os.name == "nt":
            subprocess.run(["taskkill", "/PID", str(app_pid)], capture_output=True)
        else:
            try:
                proc.terminate()
            except OSError:
                pass

        wait_deadline = time.monotonic() + 12.0
        while time.monotonic() < wait_deadline:
            # Always poll the spawned Electron child on POSIX so exited processes are reaped
            # immediately instead of lingering as <defunct> zombies.
            proc_rc = proc.poll()
            app_alive = (proc_rc is None and _is_pid_alive(app_pid)) if app_pid == proc.pid else _is_pid_alive(app_pid)
            backend_alive = _is_pid_alive(backend_pid) if backend_pid else False
            if not app_alive and not backend_alive:
                clean_exit = True
                break
            time.sleep(0.3)

        if not clean_exit:
            app_alive_final = (proc.poll() is None and _is_pid_alive(app_pid)) if app_pid == proc.pid else _is_pid_alive(app_pid)
            backend_alive_final = _is_pid_alive(backend_pid) if backend_pid else False
            # Escalate cleanup so CI/dev machine isn't left with stray processes
            if os.name == "nt":
                if app_alive_final:
                    subprocess.run(["taskkill", "/PID", str(app_pid), "/T", "/F"], capture_output=True)
                if backend_alive_final:
                    subprocess.run(["taskkill", "/PID", str(backend_pid), "/T", "/F"], capture_output=True)
            else:
                for p, alive in ((app_pid, app_alive_final), (backend_pid, backend_alive_final)):
                    if alive:
                        try:
                            os.kill(p, 9)
                        except OSError:
                            pass
            raise RuntimeError(
                f"Process cleanup check failed: app_alive={app_alive_final}, backend_alive={backend_alive_final}\n{_read_diag_tails()}"
            )

        result = {
            "ok": True,
            "platform": target_os,
            "arch": target_arch,
            "executable": executable.name,
            "app_pid": app_pid,
            "backend_pid": backend_pid,
            "health": {
                "ok": health.get("ok"),
                "app": health.get("app"),
                "version": health.get("version"),
                "frozen": health.get("frozen"),
            },
            "frontend_ok": frontend_ok,
            "clean_exit": clean_exit,
            "runtime_packaged": bool(state.get("packaged")),
        }
        smoke_file = out_dir / f"smoke-desktop-{target_os}-{target_arch}.json"
        smoke_file.write_text(json.dumps(result, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
        print(f"[smoke] PASS: {json.dumps(result, ensure_ascii=False)}")
        return result
    finally:
        if proc.poll() is None:
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True)
            else:
                proc.kill()
        if backend_pid and _is_pid_alive(backend_pid):
            if os.name == "nt":
                subprocess.run(["taskkill", "/PID", str(backend_pid), "/T", "/F"], capture_output=True)
            else:
                try:
                    os.kill(backend_pid, 9)
                except OSError:
                    pass
        try:
            stdio_fh.close()
        except OSError:
            pass
        shutil.rmtree(smoke_root, ignore_errors=True)


def _is_archive_or_installer(path: Path) -> bool:
    name_low = path.name.lower()
    if name_low.startswith("."):
        return False
    if name_low.endswith((".tar.gz", ".tar.xz")):
        return True
    return path.suffix.lower() in (".exe", ".dmg", ".appimage", ".deb", ".rpm", ".zip", ".tgz", ".7z")


def collect_checksum_targets(out_dir: Path, artifacts: list[Path] | None = None) -> list[Path]:
    """Collect installers, archives, and key unpacked executables strictly inside `out_dir`."""
    out_root = out_dir.resolve()
    candidates: dict[str, Path] = {}

    def _add_if_safe(candidate: Path) -> None:
        if not candidate.is_file() or candidate.is_symlink():
            return
        try:
            resolved = candidate.resolve()
            rel = resolved.relative_to(out_root)
        except (OSError, ValueError):
            return
        if not rel.parts:
            return
        candidates[rel.as_posix()] = resolved

    for art in artifacts or []:
        _add_if_safe(Path(art))

    if out_root.is_dir():
        for entry in out_root.iterdir():
            if entry.is_file() and _is_archive_or_installer(entry):
                _add_if_safe(entry)

        exe_patterns = (
            "win-unpacked/ProbeLab.exe",
            "win-*-unpacked/ProbeLab.exe",
            "win-unpacked/resources/backend-bin/probelab-backend.exe",
            "win-*-unpacked/resources/backend-bin/probelab-backend.exe",
            "linux-unpacked/probelab",
            "linux-unpacked/probelab-desktop",
            "linux-unpacked/ProbeLab",
            "linux-unpacked/resources/backend-bin/probelab-backend",
            "mac/ProbeLab.app/Contents/MacOS/ProbeLab",
            "mac-*/ProbeLab.app/Contents/MacOS/ProbeLab",
            "mac/ProbeLab.app/Contents/Resources/backend-bin/probelab-backend",
            "mac-*/ProbeLab.app/Contents/Resources/backend-bin/probelab-backend",
        )
        for pattern in exe_patterns:
            for hit in out_root.glob(pattern):
                _add_if_safe(hit)

    return [candidates[k] for k in sorted(candidates)]


def write_checksums(
    artifacts: list[Path],
    out_dir: Path,
    *,
    include_extra_outputs: bool = True,
) -> Path:
    """Write standard LF-normalized `SHA256SUMS.txt` using safe POSIX relative paths only."""
    out_root = out_dir.resolve()
    out_root.mkdir(parents=True, exist_ok=True)
    if include_extra_outputs:
        targets = collect_checksum_targets(out_root, artifacts)
    else:
        targets = []
        seen: set[str] = set()
        for art in artifacts:
            p = Path(art)
            if not p.is_file() or p.is_symlink():
                raise ValueError(f"Refusing to checksum missing or symlink artifact: {p}")
            resolved = p.resolve()
            rel_key = resolved.relative_to(out_root).as_posix()
            if rel_key not in seen:
                seen.add(rel_key)
                targets.append(resolved)
        targets.sort(key=lambda p: p.relative_to(out_root).as_posix())

    lines: list[str] = []
    for target in targets:
        rel = target.relative_to(out_root)
        rel_posix = rel.as_posix()
        digest = _sha256_file(target)
        # Only place per-file .sha256 sidecars at out_dir root so signed app bundles stay untouched.
        if len(rel.parts) == 1:
            (out_root / f"{target.name}.sha256").write_text(
                f"{digest}  {rel_posix}\n", encoding="utf-8", newline="\n"
            )
        lines.append(f"{digest}  {rel_posix}")

    sums = out_root / "SHA256SUMS.txt"
    content = ("\n".join(lines) + "\n") if lines else ""
    sums.write_text(content, encoding="utf-8", newline="\n")
    return sums


def main() -> int:
    ap = argparse.ArgumentParser(description="Build standalone ProbeLab Electron desktop installer.")
    ap.add_argument("--source-dir", default=str(SCRIPT_DIR.parent), help="Clean ProbeLab repository root.")
    ap.add_argument("--version", default="", help="Override release version without editing desktop/package.json.")
    ap.add_argument("--platform", default="auto", choices=("auto", "windows", "macos", "linux"))
    ap.add_argument("--arch", default="auto", choices=("auto", "x64", "arm64"))
    ap.add_argument("--out-dir", default="", help="Output directory (defaults to <source-dir>/dist-electron).")
    ap.add_argument("--python", default=sys.executable, help="Python executable containing backend deps + PyInstaller.")
    ap.add_argument("--frontend-dist", default="", help="Optional prebuilt frontend/dist path to reuse read-only.")
    ap.add_argument("--skip-frontend-build", action="store_true", help="Reuse <source-dir>/frontend/dist.")
    ap.add_argument("--skip-backend-build", action="store_true", help="Reuse existing desktop/stage/backend-bin.")
    ap.add_argument("--skip-installer", action="store_true", help="Stage resources only; do not invoke electron-builder.")
    ap.add_argument("--nsis-only", action="store_true", help="Windows: build NSIS Setup.exe only (skip portable).")
    ap.add_argument("--portable-only", action="store_true", help="Windows: build Portable.exe only (skip NSIS).")
    ap.add_argument("--work-dir", default="", help="Isolated build workspace outside --source-dir (defaults to system temp dir).")
    ap.add_argument("--self-sign", action="store_true", help="Windows: sign locally with a temporary self-signed TEST cert.")
    ap.add_argument("--no-timestamp", action="store_true", help="Windows: skip RFC 3161 timestamp server during --self-sign (offline-friendly).")
    ap.add_argument("--keep-stage", action="store_true", help="Keep isolated work-dir staging artifacts after completion.")
    ap.add_argument("--smoke", action="store_true", help="Launch unpacked desktop binary and run standalone smoke test.")
    ap.add_argument("--smoke-only", action="store_true", help="Run smoke test only against an existing unpacked app.")
    ap.add_argument("--unpacked-dir", default="", help="Override executable path for --smoke-only.")
    args = ap.parse_args()

    t0 = time.perf_counter()
    source_dir = Path(args.source_dir).resolve()
    version = args.version.strip() or _read_default_version(source_dir)
    target_os = _normalize_os(args.platform)
    target_arch = _normalize_arch(args.arch)
    out_dir = Path(args.out_dir).resolve() if args.out_dir else (source_dir / "dist-electron").resolve()
    out_dir.mkdir(parents=True, exist_ok=True)

    if args.smoke_only:
        exe = Path(args.unpacked_dir).resolve() if args.unpacked_dir else _find_unpacked_executable(out_dir, target_os, target_arch)
        run_desktop_smoke(
            executable=exe,
            expected_version=version,
            target_os=target_os,
            target_arch=target_arch,
            out_dir=out_dir,
        )
        return 0

    explicit_work_dir = bool(args.work_dir.strip())
    if explicit_work_dir:
        work_dir = Path(args.work_dir).resolve()
        if work_dir == source_dir or source_dir in work_dir.parents:
            raise ValueError(
                f"--work-dir ({work_dir}) must not be inside --source-dir ({source_dir}) to keep the source tree clean."
            )
        work_dir.mkdir(parents=True, exist_ok=True)
    else:
        work_dir = Path(tempfile.mkdtemp(prefix="probelab-desktop-work-"))

    desktop_work_dir = prepare_desktop_workspace(source_dir, work_dir, reuse_node_modules=True)
    stage_dir = desktop_work_dir / "stage"
    desktop_build_dir = desktop_work_dir / "build"
    backend_stage = stage_dir / "backend-bin"
    frontend_stage = stage_dir / "frontend-dist"
    legal_stage = stage_dir / "legal"

    stage_src = work_dir / "src"
    icons_work = work_dir / "icons"

    try:
        print(f"[build_desktop] ProbeLab v{version} -> {target_os}/{target_arch} (out={out_dir}, work={work_dir})")
        build_app._copy_clean_source(source_dir, stage_src)
        align_info = build_app.align_version_and_platform_compat(stage_src, version)

        # 1. Frontend dist
        print("[build_desktop] [1/6] Staging clean frontend dist...")
        if args.frontend_dist:
            fe_src_dist = Path(args.frontend_dist).resolve()
            fe_license_dir = stage_src / "frontend"
        elif args.skip_frontend_build:
            fe_src_dist = source_dir / "frontend" / "dist"
            fe_license_dir = source_dir / "frontend"
        else:
            build_app._build_frontend(stage_src)
            fe_src_dist = stage_src / "frontend" / "dist"
            fe_license_dir = stage_src / "frontend"
        fe_count = _copy_clean_frontend_dist(fe_src_dist, frontend_stage)
        print(f"[build_desktop] Staged {fe_count} frontend dist files (sourcemaps stripped).")

        # 2. Icons
        print("[build_desktop] [2/6] Generating native application icons...")
        icon_paths = _stage_icons(icons_work, desktop_build_dir)

        # 3. Embedded PyInstaller backend
        print("[build_desktop] [3/6] Freezing embedded PyInstaller backend...")
        if args.skip_backend_build:
            bin_name = "probelab-backend.exe" if target_os == "windows" else "probelab-backend"
            bin_path = backend_stage / bin_name
            if not bin_path.is_file():
                src_backend_stage = source_dir / "desktop" / "stage" / "backend-bin"
                if (src_backend_stage / bin_name).is_file():
                    shutil.copytree(src_backend_stage, backend_stage, symlinks=True)
            if not bin_path.is_file():
                raise FileNotFoundError(f"--skip-backend-build requested but missing: {bin_path}")
            backend_info: dict[str, Any] = {"binary": str(bin_path), "reused": True}
        else:
            backend_info = _build_embedded_backend(
                stage_src=stage_src,
                work_dir=work_dir,
                backend_stage_dir=backend_stage,
                target_os=target_os,
                icon_paths=icon_paths,
                py_exe=args.python,
            )

        # 4. Legal notices & licenses
        print("[build_desktop] [4/6] Collecting third-party license notices...")
        lic_summary = _stage_legal(
            stage_src=stage_src,
            legal_stage_dir=legal_stage,
            fe_license_dir=fe_license_dir,
            py_exe=args.python,
        )

        # 5. Audit staged resources
        audit = _audit_stage_tree(stage_dir)
        print(f"[build_desktop] Stage audit PASS: {audit['file_count']} files, {audit['total_bytes'] / (1024*1024):.1f} MiB")

        if args.skip_installer:
            print("[build_desktop] --skip-installer set; staging complete.")
            return 0

        # 6. Build Electron installer(s) inside isolated desktop workspace (zero source pollution)
        print("[build_desktop] [5/6] Packaging native installer via electron-builder...")
        _ensure_desktop_node_modules(desktop_work_dir)
        _run_electron_builder(
            desktop_dir=desktop_work_dir,
            out_dir=out_dir,
            version=version,
            target_os=target_os,
            target_arch=target_arch,
            nsis_only=args.nsis_only,
            portable_only=args.portable_only,
        )

        artifacts = _normalize_linux_filenames(out_dir, version) if target_os == "linux" else _collect_installer_files(out_dir)
        if not artifacts:
            raise RuntimeError(f"No installer artifacts produced in {out_dir}")

        # 7. Optional Windows self-sign test cert (offline-friendly timestamp fallback / --no-timestamp)
        sign_status, sign_detail = _detect_signing_status(target_os, args.self_sign)
        self_sign_info: dict[str, Any] | None = None
        if args.self_sign and target_os == "windows":
            self_sign_info = _self_sign_windows_artifacts(
                artifacts,
                out_dir,
                use_timestamp=not args.no_timestamp,
                allow_timestamp_fallback=True,
            )
            sign_status = self_sign_info["signing_status"]
            sign_detail = self_sign_info["detail"]

        # 8. Checksums & smoke
        print("[build_desktop] [6/6] Writing checksums and running smoke test...")
        sums_path = write_checksums(artifacts, out_dir)
        checksum_entries = [
            line for line in sums_path.read_text(encoding="utf-8").splitlines() if line.strip()
        ]

        # 9. Smoke test unpacked desktop executable
        smoke_result: dict[str, Any] | None = None
        if args.smoke:
            unpacked_exe = _find_unpacked_executable(out_dir, target_os, target_arch)
            smoke_result = run_desktop_smoke(
                executable=unpacked_exe,
                expected_version=version,
                target_os=target_os,
                target_arch=target_arch,
                out_dir=out_dir,
            )

        manifest = {
            "product": "ProbeLab",
            "packaging": "electron-embedded-backend",
            "version": version,
            "platform": target_os,
            "arch": target_arch,
            "signing_status": sign_status,
            "signing_detail": sign_detail,
            "self_sign": self_sign_info,
            "artifacts": [
                {
                    "name": p.name,
                    "size_bytes": p.stat().st_size,
                    "sha256": _sha256_file(p),
                }
                for p in artifacts
            ],
            "checksums_file": sums_path.name,
            "checksum_entries_count": len(checksum_entries),
            "alignment": align_info,
            "backend": backend_info,
            "frontend_files": fe_count,
            "stage_audit": audit,
            "third_party_licenses_summary": {
                k: v for k, v in lic_summary.items() if k != "missing_license_files"
            },
            "smoke": smoke_result,
            "elapsed_seconds": round(time.perf_counter() - t0, 2),
        }
        (out_dir / "build-manifest.json").write_text(
            json.dumps(manifest, indent=2, ensure_ascii=False) + "\n", encoding="utf-8"
        )
        print(f"[build_desktop] DONE in {manifest['elapsed_seconds']}s — {len(artifacts)} artifact(s) in {out_dir}")
        for a in manifest["artifacts"]:
            print(f"  - {a['name']} ({a['size_bytes'] / (1024*1024):.1f} MiB) sha256={a['sha256'][:16]}...")
        return 0
    finally:
        if not args.keep_stage and not explicit_work_dir:
            _safe_remove_dir(work_dir)
        elif args.keep_stage:
            print(f"[build_desktop] Kept isolated staging workspace at: {work_dir}")


if __name__ == "__main__":
    raise SystemExit(main())
