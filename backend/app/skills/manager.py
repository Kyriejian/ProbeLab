"""SKILL.md discovery, parsing, enable/disable state, and explicit/auto turn skill routing."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from ..config import APP_ROOT, DATA_ROOT, DEFAULT_SKILLS_DIR, USER_SKILLS_DIR, load_config, save_config

SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,63}$", re.ASCII)
EXPLICIT_REF_RE = re.compile(r"@\[skill:(?:(?:local|official):)?([a-z0-9][a-z0-9_-]{0,63})\|[^\]\n|]+\]", re.I)
SLASH_CMD_RE = re.compile(r"^\s*/(?:(?:local|official):)?([a-z0-9][a-z0-9_-]{0,63})(?=\s|$)", re.I)
SLIDE_INTENT_RE = re.compile(r"幻灯片|演示文稿|组会|答辩|汇报|slides?|slide deck|powerpoint|pptx?|beamer", re.I)
GENERIC_STOPWORDS = {
    "skill", "agent", "task", "work", "help", "support", "content", "file", "files", "data",
    "generate", "create", "analysis", "using", "based", "user", "document", "provide",
    "技能", "任务", "工作", "帮助", "支持", "内容", "文件", "数据", "生成", "创建", "分析", "使用",
}


def parse_skill_markdown(raw_bytes: bytes) -> dict[str, str]:
    if len(raw_bytes) > 256 * 1024:
        raise ValueError("SKILL.md exceeds 256 KiB limit.")
    text = raw_bytes.decode("utf-8-sig").replace("\r\n", "\n")
    m = re.fullmatch(r"---[ \t]*\n([\s\S]*?)\n---[ \t]*\n([\s\S]+)", text)
    if not m:
        raise ValueError("SKILL.md must begin with YAML frontmatter (--- ... ---) followed by instructions.")
    meta = yaml.safe_load(m.group(1)) or {}
    if not isinstance(meta, dict):
        raise ValueError("Invalid YAML frontmatter in SKILL.md.")
    name = str(meta.get("name") or "").strip().lower()
    desc = " ".join(str(meta.get("description") or "").split()).strip()
    body = m.group(2).strip()
    if not name or not desc or not body:
        raise ValueError("SKILL.md requires non-empty name, description, and body.")
    slug = re.sub(r"[^a-z0-9_-]+", "-", name).strip("-")[:64]
    if not SLUG_RE.match(slug):
        raise ValueError(f"Invalid skill slug: {name}")
    return {"slug": slug, "name": str(meta.get("name") or slug), "description": desc[:320], "body": body}


def _skill_roots() -> list[tuple[str, Path]]:
    cfg = load_config()
    roots: list[tuple[str, Path]] = [("builtin", DEFAULT_SKILLS_DIR)]
    seen = {DEFAULT_SKILLS_DIR.resolve()}
    if DATA_ROOT != APP_ROOT and USER_SKILLS_DIR.is_dir():
        ur = USER_SKILLS_DIR.resolve()
        if ur not in seen:
            seen.add(ur)
            roots.append(("user", USER_SKILLS_DIR))
    for extra in cfg.extra_skill_dirs:
        p = Path(extra).expanduser().resolve()
        if p.is_dir() and p not in seen:
            seen.add(p)
            roots.append(("mounted", p))
    return roots


def list_all_skills(search: str = "", include_body: bool = False) -> list[dict[str, Any]]:
    cfg = load_config()
    disabled = set(cfg.disabled_skills)
    by_slug: dict[str, dict[str, Any]] = {}
    q = search.strip().lower()

    for source_label, root in _skill_roots():
        if not root.is_dir():
            continue
        for entry in sorted(root.iterdir(), key=lambda p: p.name.lower()):
            if not entry.is_dir():
                continue
            skill_file = entry / "SKILL.md"
            if not skill_file.is_file():
                continue
            try:
                parsed = parse_skill_markdown(skill_file.read_bytes())
            except Exception:
                continue
            slug = parsed["slug"]
            if slug in by_slug:
                continue
            ref_files = [
                f.relative_to(entry).as_posix()
                for f in sorted(entry.rglob("*"))
                if f.is_file() and f.name != "SKILL.md"
            ][:50]
            item = {
                "slug": slug,
                "name": parsed["name"],
                "description": parsed["description"],
                "source": source_label,
                "directory": str(entry),
                "enabled": slug not in disabled,
                "reference_count": len(ref_files),
                "files": ["SKILL.md"] + ref_files,
            }
            if include_body:
                item["body"] = parsed["body"]
            if q and q not in f"{slug} {item['name']} {item['description']}".lower():
                continue
            by_slug[slug] = item
    return list(by_slug.values())


def get_skill_detail(slug: str) -> dict[str, Any] | None:
    target = slug.strip().lower()
    for sk in list_all_skills(include_body=True):
        if sk["slug"] == target:
            return sk
    return None


def set_skill_enabled(slug: str, enabled: bool) -> dict[str, Any]:
    cfg = load_config()
    s = slug.strip().lower()
    disabled = set(cfg.disabled_skills)
    if enabled:
        disabled.discard(s)
    else:
        disabled.add(s)
    cfg.disabled_skills = sorted(disabled)
    save_config(cfg)
    return {"slug": s, "enabled": enabled}


def mount_skill_directory(path_str: str) -> dict[str, Any]:
    p = Path(path_str).expanduser().resolve()
    if not p.is_dir():
        raise ValueError(f"技能目录不存在：{p}")
    cfg = load_config()
    norm = str(p)
    if norm not in cfg.extra_skill_dirs and p != DEFAULT_SKILLS_DIR.resolve():
        cfg.extra_skill_dirs.append(norm)
        save_config(cfg)
    count = sum(1 for child in p.iterdir() if child.is_dir() and (child / "SKILL.md").is_file())
    return {"path": norm, "skill_count": count, "extra_skill_dirs": cfg.extra_skill_dirs}


def unmount_skill_directory(path_str: str) -> dict[str, Any]:
    cfg = load_config()
    target = str(Path(path_str).expanduser().resolve())
    cfg.extra_skill_dirs = [d for d in cfg.extra_skill_dirs if str(Path(d).expanduser().resolve()) != target]
    save_config(cfg)
    return {"extra_skill_dirs": cfg.extra_skill_dirs}


def resolve_turn_skills(prompt: str, explicit_skills: list[str] | None = None, limit: int = 4) -> list[dict[str, Any]]:
    """Resolve explicit (@[skill:...], /slug, UI pills) + auto-scored skills for a chat turn."""
    catalog = [s for s in list_all_skills(include_body=True) if s["enabled"]]
    by_slug = {s["slug"]: s for s in catalog}
    selected_slugs: list[str] = []

    def add_slug(raw: str) -> None:
        s = raw.strip().lower()
        alias_map = {"ppt": "scientific-slides", "pptx": "scientific-slides", "slides": "scientific-slides"}
        if s not in by_slug and s in alias_map and alias_map[s] in by_slug:
            s = alias_map[s]
        if s in by_slug and s not in selected_slugs:
            selected_slugs.append(s)

    for s in explicit_skills or []:
        add_slug(s)
    for m in EXPLICIT_REF_RE.finditer(prompt):
        add_slug(m.group(1))
    sm = SLASH_CMD_RE.match(prompt)
    if sm and sm.group(1).lower() not in {"compact", "goal"}:
        add_slug(sm.group(1))

    if selected_slugs:
        return [by_slug[s] for s in selected_slugs[:limit]]

    # Auto intent scoring when no explicit skill was selected
    clean_prompt = re.sub(r"```[\s\S]*?```", " ", prompt).lower()
    if len(clean_prompt.strip()) < 6:
        return []
    tokens = {
        tok
        for tok in re.findall(r"[a-z0-9][a-z0-9_-]{2,}|[\u4e00-\u9fff]{2,}", clean_prompt)
        if tok not in GENERIC_STOPWORDS
    }
    scored: list[tuple[int, str]] = []
    if SLIDE_INTENT_RE.search(clean_prompt):
        for pref in ("scientific-slides", "pptx", "pptx-posters"):
            if pref in by_slug:
                scored.append((40, pref))
                break

    for sk in catalog:
        score = 0
        slug = sk["slug"]
        haystack = f"{slug} {sk['name']} {sk['description']}".lower()
        if slug in clean_prompt:
            score += 30
        for tok in tokens:
            if tok in slug:
                score += 12
            elif tok in haystack:
                score += 5
        if score >= 14:
            scored.append((score, slug))

    scored.sort(key=lambda pair: (-pair[0], pair[1]))
    seen: set[str] = set()
    picked: list[dict[str, Any]] = []
    for _, slug in scored:
        if slug not in seen:
            seen.add(slug)
            picked.append(by_slug[slug])
            if len(picked) >= limit:
                break
    return picked
