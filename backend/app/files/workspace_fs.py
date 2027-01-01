"""Workspace-sandboxed filesystem service, file tickets, and Markdown export."""
from __future__ import annotations

import io
import mimetypes
import os
import re
import secrets
import shutil
import time
import zipfile
from pathlib import Path
from threading import RLock
from typing import Any

from docx import Document

_LOCK = RLock()
_TICKETS: dict[str, dict[str, Any]] = {}
TICKET_TTL_SECONDS = 3600
MAX_READ_TEXT_BYTES = 2 * 1024 * 1024
MAX_LIST_ENTRIES = 1000

PREVIEW_KINDS: dict[str, str] = {
    ".md": "markdown",
    ".markdown": "markdown",
    ".txt": "text",
    ".tex": "latex",
    ".bib": "code",
    ".py": "code",
    ".js": "code",
    ".ts": "code",
    ".tsx": "code",
    ".jsx": "code",
    ".json": "json",
    ".yaml": "code",
    ".yml": "code",
    ".toml": "code",
    ".sh": "code",
    ".ps1": "code",
    ".r": "code",
    ".cpp": "code",
    ".c": "code",
    ".h": "code",
    ".java": "code",
    ".html": "html",
    ".css": "code",
    ".csv": "table",
    ".tsv": "table",
    ".svg": "svg",
    ".png": "image",
    ".jpg": "image",
    ".jpeg": "image",
    ".webp": "image",
    ".gif": "image",
    ".tif": "image",
    ".tiff": "image",
    ".pdf": "pdf",
    ".pptx": "pptx",
    ".fasta": "sequence",
    ".fa": "sequence",
    ".fna": "sequence",
    ".faa": "sequence",
    ".gb": "sequence",
    ".pdb": "molecule",
    ".cif": "molecule",
    ".mmcif": "molecule",
    ".sdf": "molecule",
    ".mol": "molecule",
    ".mol2": "molecule",
    ".xyz": "molecule",
    ".stl": "mesh",
    ".obj": "mesh",
    ".ply": "mesh",
    ".glb": "mesh",
    ".gltf": "mesh",
    ".dcm": "volume",
    ".dicom": "volume",
    ".nii": "volume",
    ".npy": "array",
    ".npz": "array",
}


def detect_preview_kind(path: Path) -> str:
    lower = path.name.lower()
    if lower.endswith(".nii.gz"):
        return "volume"
    return PREVIEW_KINDS.get(path.suffix.lower(), "binary")


_WIN_DRIVE_RELATIVE_RE = re.compile(r"^[A-Za-z]:(?![/\\])")
_WIN_DRIVE_ABS_RE = re.compile(r"^[A-Za-z]:[/\\]")


def resolve_safe_path(root: str | Path, relative_or_abs: str = "") -> Path:
    raw_root = Path(root).expanduser()
    base = raw_root.resolve()
    base.mkdir(parents=True, exist_ok=True)
    orig = str(relative_or_abs or "").strip()
    if "\x00" in orig:
        raise ValueError("文件路径包含非法字符，请修正后重试。")
    if not orig or orig == ".":
        return base
    # Block Windows UNC / network share / device paths BEFORE any filesystem .resolve()
    if orig.startswith(("\\\\", "//")):
        raise ValueError("访问被拒绝：禁止访问网络共享或设备路径（UNC）。")
    # Block Windows drive-relative paths like "C:foo.txt" BEFORE any .resolve()
    if _WIN_DRIVE_RELATIVE_RE.match(orig):
        raise ValueError("访问被拒绝：禁止使用盘符相对路径。")
    raw = orig.replace("\\", "/")
    if raw.startswith("//"):
        raise ValueError("访问被拒绝：禁止访问网络共享或设备路径（UNC）。")

    # Pre-check lexical normalized prefix before touching the filesystem / network
    base_norm = os.path.normcase(os.path.normpath(str(base)))
    raw_base_norm = os.path.normcase(os.path.normpath(str(raw_root)))
    is_abs = Path(orig).is_absolute() or bool(_WIN_DRIVE_ABS_RE.match(orig)) or raw.startswith("/")
    if is_abs:
        cand_norm = os.path.normcase(os.path.normpath(orig))
        allowed_bases = (base_norm, raw_base_norm)
        if not any(cand_norm == b or cand_norm.startswith(b + os.sep) for b in allowed_bases):
            raise ValueError("访问被拒绝：路径超出当前工作区范围。")
        cand = Path(orig)
        resolved = cand.resolve(strict=False)
    else:
        joined_norm = os.path.normcase(os.path.normpath(os.path.join(str(base), orig)))
        if not (joined_norm == base_norm or joined_norm.startswith(base_norm + os.sep)):
            raise ValueError("访问被拒绝：路径超出当前工作区范围。")
        resolved = (base / raw).resolve(strict=False)

    try:
        resolved.relative_to(base)
    except ValueError as exc:
        raise ValueError("访问被拒绝：路径超出当前工作区范围。") from exc
    # Check existing symlink targets stay inside base
    parent = resolved
    while not parent.exists() and parent != base:
        parent = parent.parent
    if parent.exists():
        real_parent = parent.resolve(strict=True)
        try:
            real_parent.relative_to(base)
        except ValueError as exc:
            raise ValueError("访问被拒绝：符号链接指向当前工作区之外。") from exc
    return resolved


def issue_file_ticket(conversation_id: str, root: str | Path) -> dict[str, Any]:
    base = Path(root).expanduser().resolve()
    base.mkdir(parents=True, exist_ok=True)
    token = secrets.token_urlsafe(32)
    now = time.time()
    with _LOCK:
        for k in [k for k, v in _TICKETS.items() if v["expires"] <= now]:
            _TICKETS.pop(k, None)
        _TICKETS[token] = {
            "conversation_id": conversation_id,
            "root": base,
            "expires": now + TICKET_TTL_SECONDS,
        }
    return {"ticket": token, "ttl_ms": TICKET_TTL_SECONDS * 1000}


def verify_file_ticket(ticket: str) -> Path:
    with _LOCK:
        entry = _TICKETS.get(ticket)
        if not entry or entry["expires"] <= time.time():
            _TICKETS.pop(ticket, None)
            raise ValueError("文件访问凭证无效或已过期，请刷新页面后重试。")
        return entry["root"]


def list_workspace_tree(root: str | Path, subpath: str = "") -> list[dict[str, Any]]:
    base = Path(root).expanduser().resolve()
    target = resolve_safe_path(base, subpath)
    if not target.is_dir():
        raise ValueError("目标路径不是目录，请重新选择。")
    items: list[dict[str, Any]] = []
    count = 0

    def walk(directory: Path, depth: int) -> None:
        nonlocal count
        if depth > 6 or count >= MAX_LIST_ENTRIES:
            return
        try:
            children = sorted(
                directory.iterdir(),
                key=lambda p: (not p.is_dir(), p.name.lower()),
            )
        except OSError:
            return
        for child in children:
            if count >= MAX_LIST_ENTRIES:
                break
            if child.name in {".git", "__pycache__", "node_modules", ".venv"}:
                continue
            rel = child.relative_to(base).as_posix()
            count += 1
            try:
                st = child.stat()
            except OSError:
                continue
            if child.is_dir():
                items.append(
                    {
                        "name": child.name,
                        "path": rel,
                        "is_dir": True,
                        "size": 0,
                        "mtime": st.st_mtime,
                        "preview_kind": "directory",
                    }
                )
                walk(child, depth + 1)
            else:
                items.append(
                    {
                        "name": child.name,
                        "path": rel,
                        "is_dir": False,
                        "size": st.st_size,
                        "mtime": st.st_mtime,
                        "preview_kind": detect_preview_kind(child),
                        "mime": mimetypes.guess_type(child.name)[0] or "application/octet-stream",
                    }
                )

    walk(target, 0)
    return items


def read_workspace_file(root: str | Path, rel_path: str) -> dict[str, Any]:
    base = Path(root).expanduser().resolve()
    target = resolve_safe_path(base, rel_path)
    if not target.is_file():
        raise FileNotFoundError(f"未找到文件：{rel_path}，请刷新文件列表后重试。")
    st = target.stat()
    kind = detect_preview_kind(target)
    mime = mimetypes.guess_type(target.name)[0] or "application/octet-stream"
    result: dict[str, Any] = {
        "name": target.name,
        "path": target.relative_to(base).as_posix(),
        "size": st.st_size,
        "mtime": st.st_mtime,
        "preview_kind": kind,
        "mime": mime,
    }
    if kind in {"markdown", "text", "latex", "code", "json", "html", "table", "svg", "sequence"}:
        raw = target.read_bytes()[:MAX_READ_TEXT_BYTES]
        result["content"] = raw.decode("utf-8", errors="replace")
        result["truncated"] = st.st_size > MAX_READ_TEXT_BYTES
    return result


def write_workspace_file(root: str | Path, rel_path: str, content: str) -> dict[str, Any]:
    base = Path(root).expanduser().resolve()
    target = resolve_safe_path(base, rel_path)
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(content, encoding="utf-8")
    return read_workspace_file(base, target.relative_to(base).as_posix())


def delete_workspace_path(root: str | Path, rel_path: str) -> None:
    base = Path(root).expanduser().resolve()
    target = resolve_safe_path(base, rel_path)
    if target == base:
        raise ValueError("不能删除工作区根目录，请选择具体文件或子目录。")
    if target.is_dir():
        shutil.rmtree(target)
    elif target.exists():
        target.unlink()


def create_workspace_zip(root: str | Path, rel_path: str = "") -> bytes:
    base = Path(root).expanduser().resolve()
    target = resolve_safe_path(base, rel_path)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        if target.is_file():
            zf.write(target, target.name)
        elif target.is_dir():
            for child in target.rglob("*"):
                if child.is_file() and "__pycache__" not in child.parts:
                    zf.write(child, child.relative_to(target).as_posix())
    return buf.getvalue()


def export_markdown_bytes(markdown_text: str, fmt: str, title: str = "Research Document") -> tuple[bytes, str, str]:
    """Export Markdown content to docx, txt, md, or print-ready html."""
    fmt = fmt.lower().strip()
    if fmt == "md":
        return markdown_text.encode("utf-8"), "text/markdown; charset=utf-8", f"{title}.md"
    if fmt == "txt":
        plain = re.sub(r"```[\s\S]*?```", lambda m: m.group(0).strip("`"), markdown_text)
        plain = re.sub(r"[#*_`>\[\]]", "", plain)
        return plain.encode("utf-8"), "text/plain; charset=utf-8", f"{title}.txt"
    if fmt == "docx":
        doc = Document()
        in_code = False
        code_lines: list[str] = []
        for line in markdown_text.replace("\r\n", "\n").splitlines():
            stripped = line.strip()
            if stripped.startswith("```"):
                if in_code:
                    p = doc.add_paragraph("\n".join(code_lines))
                    p.style = "No Spacing"
                    code_lines = []
                    in_code = False
                else:
                    in_code = True
                continue
            if in_code:
                code_lines.append(line)
                continue
            if stripped.startswith("# "):
                doc.add_heading(stripped[2:].strip(), level=1)
            elif stripped.startswith("## "):
                doc.add_heading(stripped[3:].strip(), level=2)
            elif stripped.startswith("### "):
                doc.add_heading(stripped[4:].strip(), level=3)
            elif stripped.startswith(("- ", "* ")):
                doc.add_paragraph(stripped[2:].strip(), style="List Bullet")
            elif re.match(r"^\d+\.\s+", stripped):
                doc.add_paragraph(re.sub(r"^\d+\.\s+", "", stripped), style="List Number")
            elif stripped:
                clean = re.sub(r"\*\*(.+?)\*\*", r"\1", stripped)
                clean = re.sub(r"`(.+?)`", r"\1", clean)
                doc.add_paragraph(clean)
        buf = io.BytesIO()
        doc.save(buf)
        return (
            buf.getvalue(),
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            f"{title}.docx",
        )
    raise ValueError(f"Unsupported export format: {fmt}")
