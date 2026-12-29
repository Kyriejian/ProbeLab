"""Package a built Linux x86_64 ProbeLab onedir tree into native `.deb` and `.rpm` packages.

Produces:
- ProbeLab-<version>-Linux-amd64.deb      (+ .sha256)
- ProbeLab-<version>-Linux-x86_64.rpm     (+ .sha256)

Install layout (read-only system paths; user data stays strictly in `$XDG_DATA_HOME/probelab`
or `$PROBELAB_DATA_DIR`, preserved across upgrades and package removals):
- /opt/probelab/                          (ProbeLab binary, _internal/, LICENSE, THIRD_PARTY_*)
- /usr/bin/probelab                       (POSIX launcher forwarding args to /opt/probelab/ProbeLab)
- /usr/share/applications/probelab.desktop
- /usr/share/icons/hicolor/{256x256,512x512}/apps/probelab.png
- /usr/share/doc/probelab/{LICENSE,THIRD_PARTY_NOTICES.md,copyright}

RPM safety:
- Explicitly disables binary stripping (`%global __strip /bin/true`, `%global debug_package %{nil}`)
  and auto-dependency scanning (`AutoReqProv: no`, `%global _build_id_links none`) so `rpmbuild`
  NEVER corrupts PyInstaller's embedded CArchive/PYZ payload or emits bogus private `.so` Requires.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
import shutil
import stat
import subprocess
from pathlib import Path

DESKTOP_ENTRY = """[Desktop Entry]
Type=Application
Name=ProbeLab
GenericName=Scientific Research Workbench
Comment=Local-first scientific research workbench with offline replication and evidence review
Exec=/usr/bin/probelab
Icon=probelab
Terminal=false
Categories=Science;Education;Development;
StartupNotify=true
"""

USR_BIN_WRAPPER = """#!/bin/sh
exec /opt/probelab/ProbeLab "$@"
"""


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as fh:
        for chunk in iter(lambda: fh.read(1024 * 1024), b""):
            h.update(chunk)
    return h.hexdigest()


def _chmod_exec(path: Path) -> None:
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH | stat.S_IRUSR | stat.S_IRGRP | stat.S_IROTH)


def _stage_linux_root(
    *,
    bundle_dir: Path,
    icon_256: Path,
    icon_512: Path,
    root_dir: Path,
) -> int:
    """Populate a clean FHS staging tree under `root_dir` and return installed size in KiB."""
    if root_dir.exists():
        shutil.rmtree(root_dir)
    opt_dir = root_dir / "opt" / "probelab"
    bin_dir = root_dir / "usr" / "bin"
    app_dir = root_dir / "usr" / "share" / "applications"
    ico256_dir = root_dir / "usr" / "share" / "icons" / "hicolor" / "256x256" / "apps"
    ico512_dir = root_dir / "usr" / "share" / "icons" / "hicolor" / "512x512" / "apps"
    doc_dir = root_dir / "usr" / "share" / "doc" / "probelab"
    for d in (bin_dir, app_dir, ico256_dir, ico512_dir, doc_dir):
        d.mkdir(parents=True, exist_ok=True)

    shutil.copytree(bundle_dir, opt_dir, symlinks=True)
    _chmod_exec(opt_dir / "ProbeLab")

    launcher = bin_dir / "probelab"
    launcher.write_text(USR_BIN_WRAPPER, encoding="utf-8", newline="\n")
    _chmod_exec(launcher)

    desktop_file = app_dir / "probelab.desktop"
    desktop_file.write_text(DESKTOP_ENTRY, encoding="utf-8", newline="\n")
    desktop_file.chmod(0o644)

    shutil.copy2(icon_256, ico256_dir / "probelab.png")
    (ico256_dir / "probelab.png").chmod(0o644)
    shutil.copy2(icon_512, ico512_dir / "probelab.png")
    (ico512_dir / "probelab.png").chmod(0o644)

    for doc_name in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
        src_doc = bundle_dir / doc_name
        if src_doc.is_file():
            shutil.copy2(src_doc, doc_dir / doc_name)
            (doc_dir / doc_name).chmod(0o644)
    if (bundle_dir / "LICENSE").is_file():
        shutil.copy2(bundle_dir / "LICENSE", doc_dir / "copyright")
        (doc_dir / "copyright").chmod(0o644)

    total_bytes = sum(f.stat().st_size for f in root_dir.rglob("*") if f.is_file() and not f.is_symlink())
    return max(1, (total_bytes + 1023) // 1024)


def build_deb(
    *,
    bundle_dir: Path,
    icon_256: Path,
    icon_512: Path,
    version: str,
    out_dir: Path,
) -> dict:
    deb_name = f"ProbeLab-{version}-Linux-amd64.deb"
    out_deb = out_dir / deb_name
    stage = out_dir / "_deb_stage"
    try:
        installed_kb = _stage_linux_root(
            bundle_dir=bundle_dir,
            icon_256=icon_256,
            icon_512=icon_512,
            root_dir=stage,
        )
        debian_dir = stage / "DEBIAN"
        debian_dir.mkdir(parents=True, exist_ok=True)
        debian_dir.chmod(0o755)

        control_txt = (
            "Package: probelab\n"
            f"Version: {version}\n"
            "Section: science\n"
            "Priority: optional\n"
            "Architecture: amd64\n"
            f"Installed-Size: {installed_kb}\n"
            "Depends: libc6, zlib1g\n"
            "Maintainer: ProbeLab Contributors <https://github.com/Kyriejian/ProbeLab>\n"
            "Homepage: https://github.com/Kyriejian/ProbeLab\n"
            "Description: Local-first scientific research workbench\n"
            " ProbeLab is a local-first scientific research workbench supporting offline\n"
            " literature replication, audit packs, compound-clause evidence review, and\n"
            " optional user-configured local or cloud LLM models via 127.0.0.1.\n"
        )
        ctrl_path = debian_dir / "control"
        ctrl_path.write_text(control_txt, encoding="utf-8", newline="\n")
        ctrl_path.chmod(0o644)

        postinst = (
            "#!/bin/sh\n"
            "set -e\n"
            "if command -v update-desktop-database >/dev/null 2>&1; then\n"
            "  update-desktop-database -q /usr/share/applications || true\n"
            "fi\n"
            "if command -v gtk-update-icon-cache >/dev/null 2>&1; then\n"
            "  gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true\n"
            "fi\n"
        )
        for hook in ("postinst", "postrm"):
            hp = debian_dir / hook
            hp.write_text(postinst, encoding="utf-8", newline="\n")
            hp.chmod(0o755)

        subprocess.run(
            ["dpkg-deb", "--build", "--root-owner-group", str(stage), str(out_deb)],
            check=True,
        )
    finally:
        shutil.rmtree(stage, ignore_errors=True)

    sha = _sha256_file(out_deb)
    sha_path = out_dir / f"{deb_name}.sha256"
    sha_path.write_text(f"{sha}  {deb_name}\n", encoding="utf-8")
    return {
        "format": "deb",
        "installer_file": deb_name,
        "installer_path": str(out_deb),
        "bytes": out_deb.stat().st_size,
        "sha256": sha,
        "sha256_file": str(sha_path),
    }


def render_rpm_spec(*, version: str, stage_root: Path) -> str:
    """Render an rpmbuild .spec file that strictly preserves PyInstaller's ELF payload."""
    # RPM Version cannot contain '-' (use '~' if prerelease); for 1.0.0 it is clean '1.0.0'.
    rpm_ver = version.replace("-", "~")
    return f"""%global __strip /bin/true
%global __objdump /bin/true
%global debug_package %{{nil}}
%global _build_id_links none
%global __brp_strip %{{nil}}
%global __brp_strip_comment_note %{{nil}}
%global __brp_strip_static_archive %{{nil}}
%global __brp_check_rpaths %{{nil}}

Name:           probelab
Version:        {rpm_ver}
Release:        1%{{?dist}}
Summary:        Local-first scientific research workbench
License:        Apache-2.0
URL:            https://github.com/Kyriejian/ProbeLab
AutoReqProv:    no

%description
ProbeLab is a local-first scientific research workbench supporting offline
literature replication, audit packs, compound-clause evidence review, and
optional user-configured local or cloud LLM models via 127.0.0.1.

%install
rm -rf %{{buildroot}}
mkdir -p %{{buildroot}}
cp -a "{stage_root}/." %{{buildroot}}/

%files
%defattr(-,root,root,-)
/opt/probelab
/usr/bin/probelab
/usr/share/applications/probelab.desktop
/usr/share/icons/hicolor/256x256/apps/probelab.png
/usr/share/icons/hicolor/512x512/apps/probelab.png
/usr/share/doc/probelab

%post
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database -q /usr/share/applications || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true
fi

%postun
if command -v update-desktop-database >/dev/null 2>&1; then
  update-desktop-database -q /usr/share/applications || true
fi
if command -v gtk-update-icon-cache >/dev/null 2>&1; then
  gtk-update-icon-cache -q -t -f /usr/share/icons/hicolor || true
fi
"""


def build_rpm(
    *,
    bundle_dir: Path,
    icon_256: Path,
    icon_512: Path,
    version: str,
    out_dir: Path,
) -> dict:
    rpm_name = f"ProbeLab-{version}-Linux-x86_64.rpm"
    out_rpm = out_dir / rpm_name
    topdir = out_dir / "_rpmbuild"
    stage_root = topdir / "STAGE"
    try:
        for sub in ("BUILD", "RPMS", "SOURCES", "SPECS", "SRPMS", "BUILDROOT"):
            (topdir / sub).mkdir(parents=True, exist_ok=True)
        _stage_linux_root(
            bundle_dir=bundle_dir,
            icon_256=icon_256,
            icon_512=icon_512,
            root_dir=stage_root,
        )
        spec_path = topdir / "SPECS" / "probelab.spec"
        spec_path.write_text(render_rpm_spec(version=version, stage_root=stage_root), encoding="utf-8", newline="\n")

        subprocess.run(
            [
                "rpmbuild",
                "-bb",
                "--target",
                "x86_64",
                "--define",
                f"_topdir {topdir}",
                str(spec_path),
            ],
            check=True,
        )
        built_rpms = list((topdir / "RPMS").rglob("*.rpm"))
        if not built_rpms:
            raise RuntimeError(f"rpmbuild produced no .rpm file under {topdir / 'RPMS'}")
        shutil.copy2(built_rpms[0], out_rpm)
    finally:
        shutil.rmtree(topdir, ignore_errors=True)

    sha = _sha256_file(out_rpm)
    sha_path = out_dir / f"{rpm_name}.sha256"
    sha_path.write_text(f"{sha}  {rpm_name}\n", encoding="utf-8")
    return {
        "format": "rpm",
        "installer_file": rpm_name,
        "installer_path": str(out_rpm),
        "bytes": out_rpm.stat().st_size,
        "sha256": sha,
        "sha256_file": str(sha_path),
    }


def package_linux(
    *,
    bundle_dir: Path,
    icon_256: Path,
    icon_512: Path,
    version: str,
    out_dir: Path,
) -> dict:
    bundle_dir = bundle_dir.resolve()
    out_dir = out_dir.resolve()
    out_dir.mkdir(parents=True, exist_ok=True)
    if not (bundle_dir / "ProbeLab").is_file():
        raise FileNotFoundError(f"Linux ProbeLab executable missing in {bundle_dir}")

    deb_info = build_deb(
        bundle_dir=bundle_dir,
        icon_256=icon_256.resolve(),
        icon_512=icon_512.resolve(),
        version=version,
        out_dir=out_dir,
    )
    rpm_info = build_rpm(
        bundle_dir=bundle_dir,
        icon_256=icon_256.resolve(),
        icon_512=icon_512.resolve(),
        version=version,
        out_dir=out_dir,
    )
    return {
        "platform": "linux-x64",
        "packages": [deb_info, rpm_info],
    }


def main() -> int:
    ap = argparse.ArgumentParser(description="Package Linux x86_64 .deb and .rpm installers.")
    ap.add_argument("--bundle-dir", required=True, help="Path to PyInstaller dist/ProbeLab directory.")
    ap.add_argument("--icon-256", required=True)
    ap.add_argument("--icon-512", required=True)
    ap.add_argument("--version", default="1.0.0")
    ap.add_argument("--out-dir", required=True)
    args = ap.parse_args()
    res = package_linux(
        bundle_dir=Path(args.bundle_dir),
        icon_256=Path(args.icon_256),
        icon_512=Path(args.icon_512),
        version=args.version.strip(),
        out_dir=Path(args.out_dir),
    )
    print(json.dumps(res, indent=2, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
