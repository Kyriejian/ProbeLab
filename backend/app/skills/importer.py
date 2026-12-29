"""Safe GitHub public repository pull and batch ZIP skill installer."""
from __future__ import annotations

import io
import re
import secrets
import time
import zipfile
from collections import OrderedDict
from pathlib import Path, PurePosixPath
from threading import Lock
from typing import Any

import httpx

from ..config import APP_ROOT, DATA_ROOT, DEFAULT_SKILLS_DIR, IS_FROZEN, USER_SKILLS_DIR
from .manager import parse_skill_markdown


def _install_target_dir() -> Path:
    return USER_SKILLS_DIR if (IS_FROZEN or DATA_ROOT != APP_ROOT) else DEFAULT_SKILLS_DIR

GITHUB_REPO_RE = re.compile(
    r"^https://github\.com/([A-Za-z0-9][A-Za-z0-9-]{0,38})/([A-Za-z0-9_.-]{1,100})(?:\.git)?/?$"
)
MAX_ARCHIVE_BYTES = 16 * 1024 * 1024
MAX_UNPACKED_BYTES = 64 * 1024 * 1024
MAX_ENTRIES = 4096
MAX_SKILLS = 256
PREVIEW_TTL = 600

_LOCK = Lock()
_PREVIEWS: OrderedDict[str, tuple[float, str, bytes]] = OrderedDict()


def parse_github_url(url: str) -> tuple[str, str]:
    m = GITHUB_REPO_RE.match(url.strip())
    if not m:
        raise ValueError("请输入公开 GitHub 仓库首页地址，例如 https://github.com/owner/repo")
    owner, repo = m.group(1), m.group(2)
    if repo in {".", ".."}:
        raise ValueError("无效的 GitHub 仓库名称。")
    return owner, repo


def inspect_skill_zip(raw_zip: bytes) -> dict[str, Any]:
    if len(raw_zip) > MAX_ARCHIVE_BYTES:
        raise ValueError("技能压缩包超过 16 MiB 上限。")
    existing = {p.name.lower() for p in DEFAULT_SKILLS_DIR.iterdir() if p.is_dir()} if DEFAULT_SKILLS_DIR.is_dir() else set()
    target_dir = _install_target_dir()
    if target_dir.is_dir():
        existing |= {p.name.lower() for p in target_dir.iterdir() if p.is_dir()}
    try:
        zf = zipfile.ZipFile(io.BytesIO(raw_zip))
    except zipfile.BadZipFile as exc:
        raise ValueError("无效的 ZIP 压缩包。") from exc

    with zf:
        infos = zf.infolist()
        if len(infos) > MAX_ENTRIES:
            raise ValueError("压缩包条目数量超过 4,096 上限。")
        total_unpacked = sum(i.file_size for i in infos)
        if total_unpacked > MAX_UNPACKED_BYTES:
            raise ValueError("压缩包解压总大小超过 64 MiB 上限。")

        safe_files: dict[str, zipfile.ZipInfo] = {}
        for info in infos:
            if info.is_dir():
                continue
            norm = info.filename.replace("\\", "/")
            parts = PurePosixPath(norm).parts
            if norm.startswith("/") or ".." in parts or ":" in norm:
                raise ValueError(f"压缩包包含危险路径：{info.filename}")
            safe_files[norm] = info

        manifests = [p for p in safe_files if p == "SKILL.md" or p.endswith("/SKILL.md")]
        if not manifests:
            raise ValueError("压缩包中未发现任何 SKILL.md 技能定义。")

        discovered: list[dict[str, Any]] = []
        seen_slugs: set[str] = set()
        for mpath in sorted(manifests):
            prefix = mpath[: -len("SKILL.md")]
            try:
                parsed = parse_skill_markdown(zf.read(safe_files[mpath]))
            except Exception as exc:
                discovered.append({"path": mpath, "slug": "", "name": mpath, "description": "", "status": "invalid", "reason": str(exc)})
                continue
            slug = parsed["slug"]
            if slug in seen_slugs:
                discovered.append({"path": mpath, "slug": slug, "name": parsed["name"], "description": parsed["description"], "status": "duplicate", "reason": "包内存在同名技能"})
                continue
            seen_slugs.add(slug)
            member_count = sum(1 for fp in safe_files if fp.startswith(prefix))
            already = slug.lower() in existing
            discovered.append(
                {
                    "path": mpath,
                    "prefix": prefix,
                    "slug": slug,
                    "name": parsed["name"],
                    "description": parsed["description"],
                    "file_count": member_count,
                    "status": "exists" if already else "installable",
                    "reason": "本机已存在同名技能（将跳过，不覆盖）" if already else "",
                }
            )
            if len(discovered) >= MAX_SKILLS:
                break

    installable = sum(1 for s in discovered if s["status"] == "installable")
    skipped = len(discovered) - installable
    return {
        "total": len(discovered),
        "installable": installable,
        "skipped": skipped,
        "skills": discovered,
    }


def store_preview(source: str, raw_zip: bytes) -> str:
    token = secrets.token_urlsafe(24)
    now = time.time()
    with _LOCK:
        for k in [k for k, v in _PREVIEWS.items() if v[0] <= now]:
            _PREVIEWS.pop(k, None)
        _PREVIEWS[token] = (now + PREVIEW_TTL, source, raw_zip)
        while len(_PREVIEWS) > 6:
            _PREVIEWS.popitem(last=False)
    return token


def get_preview_zip(token: str) -> tuple[str, bytes]:
    now = time.time()
    with _LOCK:
        item = _PREVIEWS.get(token)
        if not item or item[0] <= now:
            _PREVIEWS.pop(token, None)
            raise ValueError("预览会话已过期（10 分钟有效期），请重新拉取或上传。")
        return item[1], item[2]


async def pull_github_preview(url: str) -> dict[str, Any]:
    owner, repo = parse_github_url(url)
    download_url = f"https://codeload.github.com/{owner}/{repo}/zip/HEAD"
    async with httpx.AsyncClient(timeout=httpx.Timeout(120.0, connect=20.0), follow_redirects=False) as client:
        resp = await client.get(
            download_url,
            headers={"Accept": "application/zip", "User-Agent": "DeepLab-Skill-Importer/1.0"},
        )
        if resp.status_code == 404:
            raise ValueError("GitHub 仓库不存在、未公开，或默认分支无可下载内容。")
        if resp.status_code >= 300:
            raise ValueError(f"GitHub 拉取失败 (HTTP {resp.status_code})，请确认地址为当前公开仓库首页。")
        raw = resp.content
    summary = inspect_skill_zip(raw)
    preview_id = store_preview(f"https://github.com/{owner}/{repo}", raw)
    return {"preview_id": preview_id, "source": f"https://github.com/{owner}/{repo}", **summary}


def install_from_preview(preview_id: str, slugs: list[str] | None = None) -> dict[str, Any]:
    source, raw_zip = get_preview_zip(preview_id)
    summary = inspect_skill_zip(raw_zip)
    wanted = {s.strip().lower() for s in (slugs or []) if s.strip()}
    target_dir = _install_target_dir()
    target_dir.mkdir(parents=True, exist_ok=True)

    installed: list[str] = []
    skipped: list[str] = []

    with zipfile.ZipFile(io.BytesIO(raw_zip)) as zf:
        all_members = {i.filename.replace("\\", "/"): i for i in zf.infolist() if not i.is_dir()}
        for item in summary["skills"]:
            slug = item.get("slug") or ""
            if not slug or item["status"] != "installable":
                if slug:
                    skipped.append(slug)
                continue
            if wanted and slug.lower() not in wanted:
                continue
            dest_dir = (target_dir / slug).resolve()
            if dest_dir.exists():
                skipped.append(slug)
                continue
            prefix = item["prefix"]
            dest_dir.mkdir(parents=True, exist_ok=True)
            for norm_path, info in all_members.items():
                if not norm_path.startswith(prefix):
                    continue
                rel = norm_path[len(prefix) :]
                if not rel or rel.startswith("/") or ".." in PurePosixPath(rel).parts:
                    continue
                target = (dest_dir / rel).resolve()
                target.relative_to(dest_dir)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(zf.read(info))
            installed.append(slug)

    return {"source": source, "installed": installed, "skipped": skipped}
