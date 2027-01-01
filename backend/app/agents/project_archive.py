"""Round 6B: Portable, sanitized, integrity-verified `.probelab.zip` project archive export & import."""
from __future__ import annotations

import datetime
import hashlib
import hmac
import io
import json
import os
import re
import shutil
import stat
import tempfile
import uuid
import zipfile
from pathlib import Path
from typing import Any

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import Response

from .. import config, storage

router = APIRouter(prefix="/api/projects", tags=["archive"])

ARCHIVE_FORMAT = "probelab-project-archive"
ARCHIVE_SCHEMA_VERSION = 1
APP_VERSION = "1.1.0"

MAX_ARCHIVE_ENTRIES = 2000
MAX_SINGLE_FILE_BYTES = 50 * 1024 * 1024
MAX_TOTAL_UNCOMPRESSED_BYTES = 250 * 1024 * 1024
MAX_ARCHIVE_UPLOAD_BYTES = 250 * 1024 * 1024
_STREAM_CHUNK_BYTES = 64 * 1024

_WIN_RESERVED_DEVICE_NAMES: frozenset[str] = frozenset({
    "CON",
    "PRN",
    "AUX",
    "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
})

SKIP_DIR_NAMES: frozenset[str] = frozenset({
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    ".pytest_cache",
    ".mypy_cache",
    ".ruff_cache",
})

SKIP_FILE_NAMES: frozenset[str] = frozenset({
    ".vault.key",
    ".env",
    ".env.local",
    "config.json",
    "license.json",
    "deeplab.sqlite3",
    "deeplab.sqlite3-wal",
    "deeplab.sqlite3-shm",
})

_SECRET_SCRUB_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-]{8,}\b"), "Bearer [REDACTED_TOKEN]"),
)
_WIN_ABS_PATH_RE = re.compile(r"\b[A-Za-z]:\\(?:[^\\/:*?\"<>|\r\n\s]+\\)*[^\\/:*?\"<>|\r\n\s]*")
_POSIX_HOME_PATH_RE = re.compile(r"/(?:Users|home)/[^\s\"'`)>]+")
_DRIVE_PREFIX_RE = re.compile(r"^[A-Za-z]:")


class ArchiveValidationError(ValueError):
    """Raised when an imported `.probelab.zip` fails security, format, or integrity checks."""


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _safe_slug(name: str, fallback: str = "project") -> str:
    cleaned = re.sub(r"[^A-Za-z0-9\-_]+", "-", str(name or "").strip()).strip("-_")
    return (cleaned[:48] or fallback).lower()


def _existing_tables(conn: Any) -> set[str]:
    rows = conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
    return {str(r["name"]) for r in rows}


def _table_columns(conn: Any, table: str) -> list[str]:
    rows = conn.execute(f"PRAGMA table_info({table})").fetchall()
    return [str(r["name"]) for r in rows]


def _rel_under(path_str: str, root: Path) -> str | None:
    if not path_str or not str(path_str).strip():
        return None
    try:
        resolved = Path(path_str).expanduser().resolve()
        rel = resolved.relative_to(root.resolve())
        return rel.as_posix()
    except Exception:
        return None


def _scrub_host_strings(value: Any, host_roots: list[str], home_str: str) -> Any:
    if isinstance(value, str):
        out = value
        for root in host_roots:
            if root and root in out:
                out = out.replace(root, "workspace")
            root_posix = root.replace("\\", "/")
            if root_posix and root_posix in out:
                out = out.replace(root_posix, "workspace")
        if home_str:
            out = out.replace(home_str, "<HOME>")
            out = out.replace(home_str.replace("\\", "/"), "<HOME>")
        for pat, repl in _SECRET_SCRUB_PATTERNS:
            out = pat.sub(repl, out)
        out = _WIN_ABS_PATH_RE.sub(lambda m: Path(m.group(0)).name or "[PATH]", out)
        out = _POSIX_HOME_PATH_RE.sub(lambda m: Path(m.group(0)).name or "[PATH]", out)
        return out
    if isinstance(value, list):
        return [_scrub_host_strings(v, host_roots, home_str) for v in value]
    if isinstance(value, dict):
        return {k: _scrub_host_strings(v, host_roots, home_str) for k, v in value.items()}
    return value


def _should_skip_file(path: Path) -> bool:
    name_lower = path.name.lower()
    if name_lower in SKIP_FILE_NAMES:
        return True
    if name_lower == ".env" or name_lower.startswith(".env."):
        return True
    if name_lower.endswith((".vault.key", ".pem", ".key")):
        return True
    if name_lower.startswith("id_rsa") or "credentials" in name_lower:
        return True
    for part in path.parts:
        if part in SKIP_DIR_NAMES:
            return True
    return False


def export_project_archive_bytes(
    project_id: str,
    *,
    max_entries: int = MAX_ARCHIVE_ENTRIES,
    max_file_bytes: int = MAX_SINGLE_FILE_BYTES,
    max_total_bytes: int = MAX_TOTAL_UNCOMPRESSED_BYTES,
) -> tuple[bytes, str, dict[str, Any]]:
    """Export a single project's DB rows and workspace assets into a sanitized `.probelab.zip`."""
    storage.init_db()
    project = storage.get_project(project_id)
    if not project:
        raise LookupError(f"找不到项目：{project_id}")

    project_cwd = Path(project["cwd"]).expanduser().resolve()
    allowed_export_roots: list[Path] = [project_cwd]
    for base_root in (Path(config.RUNTIME_DIR), Path(config.DATA_ROOT), Path(config.WORKSPACES_DIR)):
        proj_subdir = (base_root.expanduser().resolve() / "projects" / project_id).resolve()
        if proj_subdir not in allowed_export_roots:
            allowed_export_roots.append(proj_subdir)
    ws_proj_dir = (Path(config.WORKSPACES_DIR).expanduser().resolve() / project_id).resolve()
    if ws_proj_dir not in allowed_export_roots:
        allowed_export_roots.append(ws_proj_dir)

    home_str = str(Path.home().resolve())
    host_roots = sorted(
        {
            str(project_cwd),
            str(Path(config.WORKSPACES_DIR).resolve()),
            str(Path(config.RUNTIME_DIR).resolve()),
            str(Path(config.DATA_ROOT).resolve()),
        },
        key=len,
        reverse=True,
    )

    files_to_pack: dict[str, bytes] = {}
    external_asset_map: dict[str, str] = {}
    total_export_bytes = 0

    def _pack_checked_file(arc_rel: str, src_path: Path) -> None:
        nonlocal total_export_bytes
        if len(files_to_pack) >= max_entries:
            raise ArchiveValidationError(
                f"项目导出文件数超过安全上限（{max_entries}），已中止导出。"
            )
        fsize = src_path.stat().st_size
        if fsize > max_file_bytes:
            raise ArchiveValidationError(
                f"项目文件 `{src_path.name}` 大小（{fsize} 字节）超过单文件导出上限（{max_file_bytes} 字节）。"
            )
        if total_export_bytes + fsize > max_total_bytes:
            raise ArchiveValidationError(
                f"项目导出总大小超过安全上限（{max_total_bytes} 字节），已中止导出。"
            )
        data = src_path.read_bytes()
        files_to_pack[arc_rel] = data
        total_export_bytes += len(data)

    def _register_file_path(raw_path: str, asset_bucket: str, item_id: str) -> str:
        text = str(raw_path or "").strip()
        if not text or "\x00" in text or text.startswith(("\\\\", "//")):
            return ""
        cand = Path(text).expanduser()
        if cand.is_symlink():
            return ""
        try:
            resolved = cand.resolve(strict=True)
        except OSError:
            return ""
        if not resolved.is_file() or _should_skip_file(resolved) or _should_skip_file(cand):
            return ""
        # Strictly restrict export to project_cwd or current project's dedicated storage directories
        if resolved.is_relative_to(project_cwd):
            rel = resolved.relative_to(project_cwd).as_posix()
            return f"workspace/{rel}" if rel != "." else "workspace"
        if not any(resolved.is_relative_to(root) for root in allowed_export_roots):
            return ""
        resolved_key = str(resolved)
        if resolved_key in external_asset_map:
            return external_asset_map[resolved_key]
        safe_name = re.sub(r"[^A-Za-z0-9._\-]+", "_", resolved.name)[:80] or "asset.bin"
        arc_rel = f"assets/{asset_bucket}/{item_id}/{safe_name}"
        _pack_checked_file(arc_rel, resolved)
        external_asset_map[resolved_key] = arc_rel
        return arc_rel

    # 1. Walk project workspace directory
    if project_cwd.is_dir():
        for root_dir, dirnames, filenames in os.walk(project_cwd, followlinks=False):
            dirnames[:] = sorted(
                d for d in dirnames
                if d not in SKIP_DIR_NAMES and not (Path(root_dir) / d).is_symlink()
            )
            for fname in sorted(filenames):
                fpath = Path(root_dir) / fname
                if fpath.is_symlink() or not fpath.is_file():
                    continue
                if _should_skip_file(fpath):
                    continue
                try:
                    real_fp = fpath.resolve(strict=True)
                except OSError:
                    continue
                if not real_fp.is_relative_to(project_cwd):
                    continue
                rel = real_fp.relative_to(project_cwd).as_posix()
                _pack_checked_file(f"workspace/{rel}", real_fp)

    # 2. Query all project-scoped tables dynamically
    tables_dump: dict[str, list[dict[str, Any]]] = {}
    with storage.get_conn() as conn:
        existing = _existing_tables(conn)

        def _fetch(sql: str, params: tuple[Any, ...]) -> list[dict[str, Any]]:
            return [dict(r) for r in conn.execute(sql, params).fetchall()]

        tables_dump["projects"] = _fetch("SELECT * FROM projects WHERE id = ?", (project_id,))

        direct_tables = (
            "project_pipelines",
            "exploration_spaces",
            "exploration_schedules",
            "conversations",
            "project_papers",
            "paper_chunks",
            "literature_matrices",
            "research_hypotheses",
            "precedent_checks",
            "knowledge_cards",
            "replication_runs",
            "brainstorm_sessions",
            "research_plans",
            "paper_projects",
            "research_boards",
            "research_missions",
        )
        for tbl in direct_tables:
            if tbl in existing:
                tables_dump[tbl] = _fetch(f"SELECT * FROM {tbl} WHERE project_id = ?", (project_id,))

        # Child tables keyed by parent IDs
        conv_ids = [r["id"] for r in tables_dump.get("conversations", [])]
        if "messages" in existing and conv_ids:
            ph = ",".join("?" for _ in conv_ids)
            tables_dump["messages"] = _fetch(
                f"SELECT * FROM messages WHERE conversation_id IN ({ph}) ORDER BY created_at ASC",
                tuple(conv_ids),
            )
        else:
            tables_dump["messages"] = []

        paper_proj_ids = [r["id"] for r in tables_dump.get("paper_projects", [])]
        if "paper_figures" in existing and paper_proj_ids:
            ph = ",".join("?" for _ in paper_proj_ids)
            tables_dump["paper_figures"] = _fetch(
                f"SELECT * FROM paper_figures WHERE paper_id IN ({ph}) ORDER BY order_index ASC",
                tuple(paper_proj_ids),
            )
        else:
            tables_dump["paper_figures"] = []

        board_ids = [r["id"] for r in tables_dump.get("research_boards", [])]
        if "board_cards" in existing and board_ids:
            ph = ",".join("?" for _ in board_ids)
            tables_dump["board_cards"] = _fetch(
                f"SELECT * FROM board_cards WHERE board_id IN ({ph}) ORDER BY order_index ASC",
                tuple(board_ids),
            )
        else:
            tables_dump["board_cards"] = []

        mission_ids = [r["id"] for r in tables_dump.get("research_missions", [])]
        if "mission_sprints" in existing and mission_ids:
            ph = ",".join("?" for _ in mission_ids)
            tables_dump["mission_sprints"] = _fetch(
                f"SELECT * FROM mission_sprints WHERE mission_id IN ({ph}) ORDER BY sprint_number ASC",
                tuple(mission_ids),
            )
        else:
            tables_dump["mission_sprints"] = []

        sprint_ids = [r["id"] for r in tables_dump.get("mission_sprints", [])]
        for child_tbl in ("sprint_contracts", "sprint_attempts", "sprint_evaluations"):
            if child_tbl in existing and sprint_ids:
                ph = ",".join("?" for _ in sprint_ids)
                tables_dump[child_tbl] = _fetch(
                    f"SELECT * FROM {child_tbl} WHERE sprint_id IN ({ph})",
                    tuple(sprint_ids),
                )
            else:
                tables_dump[child_tbl] = []

    # 3. Convert all host absolute paths in DB rows to archive-relative paths & scrub host strings
    for row in tables_dump.get("projects", []):
        row["cwd"] = "workspace"
    for row in tables_dump.get("conversations", []):
        rel = _rel_under(str(row.get("cwd") or ""), project_cwd)
        row["cwd"] = f"workspace/{rel}" if rel and rel != "." else "workspace"
    for row in tables_dump.get("paper_projects", []):
        rel = _rel_under(str(row.get("cwd") or ""), project_cwd)
        row["cwd"] = f"workspace/{rel}" if rel and rel != "." else ""
    for row in tables_dump.get("research_plans", []):
        rel = _rel_under(str(row.get("disk_dir") or ""), project_cwd)
        row["disk_dir"] = f"workspace/{rel}" if rel and rel != "." else ""
    for row in tables_dump.get("replication_runs", []):
        for col in ("folder", "run_folder", "paper_ref", "data_ref"):
            if col in row and row[col]:
                rel = _rel_under(str(row[col]), project_cwd)
                row[col] = f"workspace/{rel}" if rel and rel != "." else ""
    for row in tables_dump.get("project_papers", []):
        if row.get("local_pdf_path"):
            row["local_pdf_path"] = _register_file_path(
                str(row["local_pdf_path"]), "papers", str(row["id"])
            )
    for row in tables_dump.get("paper_figures", []):
        for col in ("file_path", "preview_path", "data_file_path"):
            if row.get(col):
                row[col] = _register_file_path(str(row[col]), "figures", f"{row['id']}_{col}")

    sanitized_tables = _scrub_host_strings(tables_dump, host_roots, home_str)
    snapshot_payload = {
        "format": ARCHIVE_FORMAT,
        "schema_version": ARCHIVE_SCHEMA_VERSION,
        "tables": sanitized_tables,
    }
    snapshot_bytes = json.dumps(snapshot_payload, ensure_ascii=False, indent=2).encode("utf-8")
    files_to_pack["db_snapshot.json"] = snapshot_bytes

    file_hashes: dict[str, str] = {}
    for rel_path in sorted(files_to_pack.keys()):
        file_hashes[rel_path] = _sha256_bytes(files_to_pack[rel_path])

    manifest: dict[str, Any] = {
        "format": ARCHIVE_FORMAT,
        "schema_version": ARCHIVE_SCHEMA_VERSION,
        "exported_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "app_version": APP_VERSION,
        "source_project_name": str(project.get("name") or ""),
        "table_counts": {tbl: len(rows) for tbl, rows in sanitized_tables.items()},
        "file_hashes": file_hashes,
    }
    manifest_bytes = json.dumps(manifest, ensure_ascii=False, indent=2).encode("utf-8")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.writestr("manifest.json", manifest_bytes)
        for rel_path in sorted(files_to_pack.keys()):
            zf.writestr(rel_path, files_to_pack[rel_path])

    filename = f"{_safe_slug(project.get('name') or project_id, fallback=project_id)}.probelab.zip"
    return buf.getvalue(), filename, manifest


def _validate_archive_member_path(raw_name: str, info: zipfile.ZipInfo) -> tuple[str, bool]:
    """Validate a zip entry against Zip Slip, drive prefixes, backslashes, and symlinks."""
    if not raw_name or "\x00" in raw_name:
        raise ArchiveValidationError("归档包含非法空路径或空字节，已拒绝导入。")
    if "\\" in raw_name:
        raise ArchiveValidationError(f"归档路径包含非法反斜杠（疑似路径穿越）：{raw_name}")
    if raw_name.startswith(("/", "~")) or _DRIVE_PREFIX_RE.match(raw_name):
        raise ArchiveValidationError(f"归档包含绝对路径或盘符路径，已拒绝导入：{raw_name}")

    mode = (info.external_attr >> 16) & 0xFFFF
    if mode:
        file_type = stat.S_IFMT(mode)
        if file_type == stat.S_IFLNK:
            raise ArchiveValidationError(f"归档包含符号链接，已拒绝导入：{raw_name}")
        if file_type not in (0, stat.S_IFREG, stat.S_IFDIR):
            raise ArchiveValidationError(f"归档包含非常规文件类型，已拒绝导入：{raw_name}")

    is_dir = raw_name.endswith("/")
    stripped = raw_name.rstrip("/")
    if not stripped:
        raise ArchiveValidationError("归档包含空目录条目，已拒绝导入。")
    parts = stripped.split("/")
    for part in parts:
        if part in ("", ".", ".."):
            raise ArchiveValidationError(f"归档路径包含越界段（.. 或非法分段），已拒绝导入：{raw_name}")
        if _DRIVE_PREFIX_RE.match(part) or ":" in part:
            raise ArchiveValidationError(f"归档路径包含非法冒号（盘符或 NTFS ADS），已拒绝导入：{raw_name}")
        if part.endswith((".", " ")):
            raise ArchiveValidationError(f"归档路径分段以点或空格结尾（Windows 兼容风险），已拒绝导入：{raw_name}")
        stem = part.split(".", 1)[0].strip().upper()
        if stem in _WIN_RESERVED_DEVICE_NAMES:
            raise ArchiveValidationError(f"归档路径包含 Windows 保留设备名（{stem}），已拒绝导入：{raw_name}")
    return "/".join(parts), is_dir


def _remap_rel_archive_path(archive_path: str, new_workspace: Path) -> str:
    raw = str(archive_path or "").strip().replace("\\", "/")
    if not raw:
        return ""
    if raw == "workspace":
        return str(new_workspace.resolve())
    if raw.startswith("workspace/"):
        sub = raw[len("workspace/") :]
        target = (new_workspace / sub).resolve()
        if not target.is_relative_to(new_workspace.resolve()):
            raise ArchiveValidationError(f"归档内部路径越界：{raw}")
        return str(target)
    if raw.startswith("assets/"):
        sub = raw[len("assets/") :]
        target = (new_workspace / "_imported_assets" / sub).resolve()
        if not target.is_relative_to(new_workspace.resolve()):
            raise ArchiveValidationError(f"归档资产路径越界：{raw}")
        return str(target)
    return ""


def import_project_archive_bytes(
    raw_bytes: bytes,
    *,
    max_entries: int = MAX_ARCHIVE_ENTRIES,
    max_file_bytes: int = MAX_SINGLE_FILE_BYTES,
    max_total_bytes: int = MAX_TOTAL_UNCOMPRESSED_BYTES,
) -> dict[str, Any]:
    """Safely verify and import a `.probelab.zip` archive into a newly allocated project_id."""
    storage.init_db()
    if not raw_bytes:
        raise ArchiveValidationError("上传的归档内容为空。")

    try:
        zf_ctx = zipfile.ZipFile(io.BytesIO(raw_bytes), mode="r")
    except zipfile.BadZipFile as exc:
        raise ArchiveValidationError("文件不是有效的 ZIP / .probelab.zip 归档。") from exc

    temp_dir = Path(tempfile.mkdtemp(prefix="probelab_import_"))
    new_workspace: Path | None = None
    try:
        temp_root = temp_dir.resolve()
        computed_hashes: dict[str, str] = {}
        seen_members: set[str] = set()
        total_uncompressed = 0

        with zf_ctx as zf:
            infos = zf.infolist()
            if len(infos) > max_entries:
                raise ArchiveValidationError(
                    f"归档条目数（{len(infos)}）超过安全上限（{max_entries}），已拒绝导入。"
                )

            # First pass: validate every member path & metadata before writing anything
            validated_entries: list[tuple[zipfile.ZipInfo, str, bool]] = []
            for info in infos:
                norm_path, is_dir = _validate_archive_member_path(info.filename, info)
                norm_key = norm_path.lower()
                if norm_key in seen_members:
                    raise ArchiveValidationError(f"归档存在重复或大小写冲突条目：{norm_path}")
                seen_members.add(norm_key)
                if not is_dir and info.file_size > max_file_bytes:
                    raise ArchiveValidationError(
                        f"归档内文件 `{norm_path}` 声明大小超出单文件上限（{max_file_bytes} 字节），已拒绝导入。"
                    )
                validated_entries.append((info, norm_path, is_dir))

            # Second pass: stream-extract to temp dir with real-time byte counting and SHA-256 hashing
            for info, norm_path, is_dir in validated_entries:
                dest = (temp_root / norm_path).resolve()
                if not dest.is_relative_to(temp_root):
                    raise ArchiveValidationError(f"归档解压目标路径越界：{norm_path}")
                if is_dir:
                    dest.mkdir(parents=True, exist_ok=True)
                    continue
                dest.parent.mkdir(parents=True, exist_ok=True)
                hasher = hashlib.sha256()
                file_written = 0
                with zf.open(info, mode="r") as src, dest.open("wb") as out:
                    while True:
                        chunk = src.read(_STREAM_CHUNK_BYTES)
                        if not chunk:
                            break
                        file_written += len(chunk)
                        total_uncompressed += len(chunk)
                        if file_written > max_file_bytes:
                            raise ArchiveValidationError(
                                f"归档文件 `{norm_path}` 实际解压大小超过单文件上限，疑似 Zip Bomb，已中止。"
                            )
                        if total_uncompressed > max_total_bytes:
                            raise ArchiveValidationError(
                                f"归档总解压大小超过安全上限（{max_total_bytes} 字节），疑似 Zip Bomb，已中止。"
                            )
                        hasher.update(chunk)
                        out.write(chunk)
                if norm_path != "manifest.json":
                    computed_hashes[norm_path] = hasher.hexdigest()

        # 3. Verify manifest & SHA-256 integrity
        manifest_path = temp_root / "manifest.json"
        if not manifest_path.is_file():
            raise ArchiveValidationError("归档缺少 manifest.json，已拒绝导入。")
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise ArchiveValidationError("manifest.json 无法解析为有效 JSON。") from exc

        if not isinstance(manifest, dict) or manifest.get("format") != ARCHIVE_FORMAT:
            raise ArchiveValidationError("归档格式标识不匹配（非 probelab-project-archive）。")
        if int(manifest.get("schema_version") or 0) != ARCHIVE_SCHEMA_VERSION:
            raise ArchiveValidationError(f"不支持的归档版本：{manifest.get('schema_version')}")

        expected_hashes = manifest.get("file_hashes")
        if not isinstance(expected_hashes, dict) or "db_snapshot.json" not in expected_hashes:
            raise ArchiveValidationError("manifest.json 缺少有效的 file_hashes 完整性清单。")

        expected_keys = set(expected_hashes.keys())
        actual_keys = set(computed_hashes.keys())
        if expected_keys != actual_keys:
            missing = sorted(expected_keys - actual_keys)
            extra = sorted(actual_keys - expected_keys)
            raise ArchiveValidationError(
                f"归档文件集合与 manifest 清单不一致（缺失={missing[:3]}，多余={extra[:3]}）。"
            )
        for rel_path, expected_digest in expected_hashes.items():
            actual_digest = computed_hashes.get(rel_path, "")
            if not isinstance(expected_digest, str) or not hmac.compare_digest(
                actual_digest.lower(), expected_digest.lower()
            ):
                raise ArchiveValidationError(f"文件 `{rel_path}` SHA-256 完整性校验失败（疑似被篡改）。")

        # 4. Load & validate db_snapshot.json
        snapshot_path = temp_root / "db_snapshot.json"
        try:
            snapshot = json.loads(snapshot_path.read_text(encoding="utf-8"))
        except Exception as exc:
            raise ArchiveValidationError("db_snapshot.json 无法解析。") from exc
        tables = snapshot.get("tables") if isinstance(snapshot, dict) else None
        if not isinstance(tables, dict) or not tables.get("projects"):
            raise ArchiveValidationError("db_snapshot.json 缺少有效项目记录。")

        src_project = dict(tables["projects"][0])
        new_project_id = uuid.uuid4().hex[:12]
        proj_name = str(src_project.get("name") or f"Imported Project {new_project_id[:6]}").strip()
        safe_slug = _safe_slug(proj_name, fallback=new_project_id)
        workspaces_root = Path(config.WORKSPACES_DIR).expanduser().resolve()
        workspaces_root.mkdir(parents=True, exist_ok=True)
        new_workspace = (workspaces_root / f"{safe_slug}_{new_project_id[:6]}").resolve()
        new_workspace.mkdir(parents=True, exist_ok=True)

        # 5. Copy verified workspace & asset files to isolated new workspace
        extracted_ws = temp_root / "workspace"
        if extracted_ws.is_dir():
            for src_file in extracted_ws.rglob("*"):
                if src_file.is_file() and not src_file.is_symlink():
                    rel = src_file.relative_to(extracted_ws)
                    dst = (new_workspace / rel).resolve()
                    if not dst.is_relative_to(new_workspace):
                        raise ArchiveValidationError("解压路径越界。")
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src_file, dst)

        extracted_assets = temp_root / "assets"
        if extracted_assets.is_dir():
            for src_file in extracted_assets.rglob("*"):
                if src_file.is_file() and not src_file.is_symlink():
                    rel = src_file.relative_to(extracted_assets)
                    dst = (new_workspace / "_imported_assets" / rel).resolve()
                    if not dst.is_relative_to(new_workspace):
                        raise ArchiveValidationError("资产解压路径越界。")
                    dst.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(src_file, dst)

        # 6. Build fresh primary-key remapping dictionaries
        conv_map = {str(r["id"]): uuid.uuid4().hex for r in tables.get("conversations", []) if r.get("id")}
        msg_map = {str(r["id"]): uuid.uuid4().hex for r in tables.get("messages", []) if r.get("id")}
        paper_map = {str(r["id"]): uuid.uuid4().hex[:16] for r in tables.get("project_papers", []) if r.get("id")}
        chunk_map = {str(r["id"]): uuid.uuid4().hex[:16] for r in tables.get("paper_chunks", []) if r.get("id")}
        matrix_map = {str(r["id"]): uuid.uuid4().hex[:16] for r in tables.get("literature_matrices", []) if r.get("id")}
        hyp_map = {str(r["id"]): f"hyp_{uuid.uuid4().hex[:12]}" for r in tables.get("research_hypotheses", []) if r.get("id")}
        pc_map = {str(r["id"]): f"pc_{uuid.uuid4().hex[:12]}" for r in tables.get("precedent_checks", []) if r.get("id")}
        kc_map = {str(r["id"]): f"kc_{uuid.uuid4().hex[:12]}" for r in tables.get("knowledge_cards", []) if r.get("id")}
        pproj_map = {str(r["id"]): f"paper_{uuid.uuid4().hex[:10]}" for r in tables.get("paper_projects", []) if r.get("id")}
        fig_map = {str(r["id"]): f"fig_{uuid.uuid4().hex[:10]}" for r in tables.get("paper_figures", []) if r.get("id")}
        rep_map = {str(r["id"]): f"rep_{uuid.uuid4().hex[:12]}" for r in tables.get("replication_runs", []) if r.get("id")}
        bs_map = {str(r["id"]): f"bs_{uuid.uuid4().hex[:12]}" for r in tables.get("brainstorm_sessions", []) if r.get("id")}
        plan_map = {str(r["id"]): f"plan_{uuid.uuid4().hex[:12]}" for r in tables.get("research_plans", []) if r.get("id")}
        board_map = {str(r["id"]): f"brd_{uuid.uuid4().hex[:12]}" for r in tables.get("research_boards", []) if r.get("id")}
        bcard_map = {str(r["id"]): f"card_{uuid.uuid4().hex[:12]}" for r in tables.get("board_cards", []) if r.get("id")}
        msn_map = {str(r["id"]): f"msn_{uuid.uuid4().hex[:12]}" for r in tables.get("research_missions", []) if r.get("id")}
        spr_map = {str(r["id"]): f"spr_{uuid.uuid4().hex[:12]}" for r in tables.get("mission_sprints", []) if r.get("id")}
        ctr_map = {str(r["id"]): f"ctr_{uuid.uuid4().hex[:12]}" for r in tables.get("sprint_contracts", []) if r.get("id")}
        att_map = {str(r["id"]): f"att_{uuid.uuid4().hex[:12]}" for r in tables.get("sprint_attempts", []) if r.get("id")}
        ev_map = {str(r["id"]): f"ev_{uuid.uuid4().hex[:12]}" for r in tables.get("sprint_evaluations", []) if r.get("id")}

        def _map_id(mapping: dict[str, str], old_val: Any) -> str:
            key = str(old_val or "")
            return mapping.get(key, "") if key else ""

        imported_counts: dict[str, int] = {}

        with storage.get_conn() as conn:
            existing = _existing_tables(conn)
            storage._ensure_literature_fts(conn)

            def _insert_row(table: str, row_data: dict[str, Any]) -> None:
                if table not in existing:
                    return
                cols = [c for c in _table_columns(conn, table) if c in row_data]
                if not cols:
                    return
                placeholders = ",".join("?" for _ in cols)
                col_list = ",".join(cols)
                conn.execute(
                    f"INSERT INTO {table} ({col_list}) VALUES ({placeholders})",
                    tuple(row_data[c] for c in cols),
                )
                imported_counts[table] = imported_counts.get(table, 0) + 1

            # 6a. Project row
            proj_row = dict(src_project)
            proj_row["id"] = new_project_id
            proj_row["cwd"] = str(new_workspace)
            _insert_row("projects", proj_row)

            # 6b. Single-row-per-project tables
            for tbl in ("project_pipelines", "exploration_spaces", "exploration_schedules"):
                for r in tables.get(tbl, []):
                    row = dict(r)
                    row["project_id"] = new_project_id
                    if tbl == "exploration_schedules":
                        row["lease"] = ""
                        row["active_cid"] = ""
                    _insert_row(tbl, row)

            # 6c. Conversations & Messages
            for r in tables.get("conversations", []):
                row = dict(r)
                row["id"] = conv_map[str(r["id"])]
                row["project_id"] = new_project_id
                row["cwd"] = _remap_rel_archive_path(str(r.get("cwd") or "workspace"), new_workspace) or str(new_workspace)
                if row.get("status") == "running":
                    row["status"] = "idle"
                    row["running_since"] = None
                _insert_row("conversations", row)

            for r in tables.get("messages", []):
                cid = _map_id(conv_map, r.get("conversation_id"))
                if not cid:
                    continue
                row = dict(r)
                row["id"] = msg_map[str(r["id"])]
                row["conversation_id"] = cid
                _insert_row("messages", row)

            # 6d. Literature Library: project_papers, paper_chunks (+ FTS), literature_matrices
            for r in tables.get("project_papers", []):
                row = dict(r)
                row["id"] = paper_map[str(r["id"])]
                row["project_id"] = new_project_id
                if row.get("local_pdf_path"):
                    row["local_pdf_path"] = _remap_rel_archive_path(str(row["local_pdf_path"]), new_workspace)
                _insert_row("project_papers", row)

            for r in tables.get("paper_chunks", []):
                pid_mapped = _map_id(paper_map, r.get("paper_id"))
                if not pid_mapped:
                    continue
                row = dict(r)
                row["id"] = chunk_map[str(r["id"])]
                row["paper_id"] = pid_mapped
                row["project_id"] = new_project_id
                _insert_row("paper_chunks", row)
                conn.execute(
                    """
                    INSERT INTO paper_chunks_fts
                    (text, chunk_id, paper_id, project_id, page_number, section, source_scope)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        str(row.get("text") or ""),
                        row["id"],
                        row["paper_id"],
                        row["project_id"],
                        int(row.get("page_number") or 0),
                        str(row.get("section") or ""),
                        str(row.get("source_scope") or "fulltext"),
                    ),
                )

            for r in tables.get("literature_matrices", []):
                row = dict(r)
                row["id"] = matrix_map[str(r["id"])]
                row["project_id"] = new_project_id
                _insert_row("literature_matrices", row)

            # 6e. Hypotheses & Precedent checks
            for r in tables.get("research_hypotheses", []):
                row = dict(r)
                row["id"] = hyp_map[str(r["id"])]
                row["project_id"] = new_project_id
                _insert_row("research_hypotheses", row)

            for r in tables.get("precedent_checks", []):
                row = dict(r)
                row["id"] = pc_map[str(r["id"])]
                row["project_id"] = new_project_id
                row["hypothesis_id"] = _map_id(hyp_map, r.get("hypothesis_id"))
                _insert_row("precedent_checks", row)

            # 6f. Knowledge cards
            for r in tables.get("knowledge_cards", []):
                row = dict(r)
                row["id"] = kc_map[str(r["id"])]
                row["project_id"] = new_project_id
                row["superseded_by"] = _map_id(kc_map, r.get("superseded_by"))
                _insert_row("knowledge_cards", row)

            # 6g. Paper projects & figures
            for r in tables.get("paper_projects", []):
                row = dict(r)
                row["id"] = pproj_map[str(r["id"])]
                row["project_id"] = new_project_id
                row["linked_conversation_id"] = _map_id(conv_map, r.get("linked_conversation_id"))
                mapped_cwd = _remap_rel_archive_path(str(r.get("cwd") or ""), new_workspace)
                if not mapped_cwd:
                    fallback_dir = (new_workspace / "paper_studio" / row["id"]).resolve()
                    fallback_dir.mkdir(parents=True, exist_ok=True)
                    mapped_cwd = str(fallback_dir)
                row["cwd"] = mapped_cwd
                _insert_row("paper_projects", row)

            for r in tables.get("paper_figures", []):
                pp_id = _map_id(pproj_map, r.get("paper_id"))
                if not pp_id:
                    continue
                row = dict(r)
                row["id"] = fig_map[str(r["id"])]
                row["paper_id"] = pp_id
                for col in ("file_path", "preview_path", "data_file_path"):
                    if row.get(col):
                        row[col] = _remap_rel_archive_path(str(row[col]), new_workspace)
                _insert_row("paper_figures", row)

            # 6h. Replication runs, brainstorm sessions, research plans
            for r in tables.get("replication_runs", []):
                row = dict(r)
                row["id"] = rep_map[str(r["id"])]
                row["project_id"] = new_project_id
                row["conversation_id"] = _map_id(conv_map, r.get("conversation_id"))
                row["assistant_message_id"] = _map_id(msg_map, r.get("assistant_message_id"))
                row["source_run_id"] = _map_id(rep_map, r.get("source_run_id"))
                for col in ("folder", "run_folder", "paper_ref", "data_ref"):
                    if row.get(col):
                        row[col] = _remap_rel_archive_path(str(row[col]), new_workspace)
                _insert_row("replication_runs", row)

            for r in tables.get("brainstorm_sessions", []):
                row = dict(r)
                row["id"] = bs_map[str(r["id"])]
                row["project_id"] = new_project_id
                _insert_row("brainstorm_sessions", row)

            for r in tables.get("research_plans", []):
                row = dict(r)
                row["id"] = plan_map[str(r["id"])]
                row["project_id"] = new_project_id
                row["conversation_id"] = _map_id(conv_map, r.get("conversation_id"))
                if row.get("disk_dir"):
                    row["disk_dir"] = _remap_rel_archive_path(str(row["disk_dir"]), new_workspace)
                _insert_row("research_plans", row)

            # 6i. Research boards & cards
            for r in tables.get("research_boards", []):
                row = dict(r)
                row["id"] = board_map[str(r["id"])]
                row["project_id"] = new_project_id
                row["source_plan_id"] = _map_id(plan_map, r.get("source_plan_id"))
                _insert_row("research_boards", row)

            for r in tables.get("board_cards", []):
                bid = _map_id(board_map, r.get("board_id"))
                if not bid:
                    continue
                row = dict(r)
                row["id"] = bcard_map[str(r["id"])]
                row["board_id"] = bid
                row["conversation_id"] = _map_id(conv_map, r.get("conversation_id"))
                row["plan_id"] = _map_id(plan_map, r.get("plan_id"))
                row["active_assistant_message_id"] = _map_id(msg_map, r.get("active_assistant_message_id"))
                row["completed_message_id"] = _map_id(msg_map, r.get("completed_message_id"))
                _insert_row("board_cards", row)

            # 6j. Missions, sprints, contracts, attempts, evaluations
            for r in tables.get("research_missions", []):
                row = dict(r)
                row["id"] = msn_map[str(r["id"])]
                row["project_id"] = new_project_id
                _insert_row("research_missions", row)

            for r in tables.get("mission_sprints", []):
                mid = _map_id(msn_map, r.get("mission_id"))
                if not mid:
                    continue
                row = dict(r)
                row["id"] = spr_map[str(r["id"])]
                row["mission_id"] = mid
                row["generator_conversation_id"] = _map_id(conv_map, r.get("generator_conversation_id"))
                row["evaluator_conversation_id"] = _map_id(conv_map, r.get("evaluator_conversation_id"))
                row["latest_attempt_id"] = _map_id(att_map, r.get("latest_attempt_id"))
                row["passed_attempt_id"] = _map_id(att_map, r.get("passed_attempt_id"))
                row["passed_evaluation_id"] = _map_id(ev_map, r.get("passed_evaluation_id"))
                _insert_row("mission_sprints", row)

            for r in tables.get("sprint_contracts", []):
                sid = _map_id(spr_map, r.get("sprint_id"))
                if not sid:
                    continue
                row = dict(r)
                row["id"] = ctr_map[str(r["id"])]
                row["sprint_id"] = sid
                _insert_row("sprint_contracts", row)

            for r in tables.get("sprint_attempts", []):
                sid = _map_id(spr_map, r.get("sprint_id"))
                mid = _map_id(msn_map, r.get("mission_id"))
                if not sid or not mid:
                    continue
                row = dict(r)
                row["id"] = att_map[str(r["id"])]
                row["project_id"] = new_project_id
                row["mission_id"] = mid
                row["sprint_id"] = sid
                row["contract_id"] = _map_id(ctr_map, r.get("contract_id"))
                row["conversation_id"] = _map_id(conv_map, r.get("conversation_id"))
                row["user_message_id"] = _map_id(msg_map, r.get("user_message_id"))
                row["assistant_message_id"] = _map_id(msg_map, r.get("assistant_message_id"))
                _insert_row("sprint_attempts", row)

            for r in tables.get("sprint_evaluations", []):
                sid = _map_id(spr_map, r.get("sprint_id"))
                cid = _map_id(ctr_map, r.get("contract_id"))
                if not sid or not cid:
                    continue
                row = dict(r)
                row["id"] = ev_map[str(r["id"])]
                row["sprint_id"] = sid
                row["contract_id"] = cid
                row["attempt_id"] = _map_id(att_map, r.get("attempt_id"))
                row["generator_conversation_id"] = _map_id(conv_map, r.get("generator_conversation_id"))
                row["evaluator_conversation_id"] = _map_id(conv_map, r.get("evaluator_conversation_id"))
                row["assistant_message_id"] = _map_id(msg_map, r.get("assistant_message_id"))
                _insert_row("sprint_evaluations", row)

        return {
            "ok": True,
            "project_id": new_project_id,
            "project_name": proj_name,
            "imported_counts": imported_counts,
            "verified_files": len(expected_hashes),
        }
    except Exception:
        if new_workspace and new_workspace.exists():
            shutil.rmtree(new_workspace, ignore_errors=True)
        raise
    finally:
        shutil.rmtree(temp_dir, ignore_errors=True)


@router.get("/{project_id}/archive/export")
def api_export_project_archive(project_id: str) -> Response:
    try:
        zip_bytes, filename, _ = export_project_archive_bytes(project_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ArchiveValidationError as exc:
        raise HTTPException(status_code=413, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"项目归档导出失败：{exc}") from exc
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.post("/archive/import")
async def api_import_project_archive(file: UploadFile = File(...)) -> dict[str, Any]:
    buf = bytearray()
    while True:
        chunk = await file.read(_STREAM_CHUNK_BYTES)
        if not chunk:
            break
        if len(buf) + len(chunk) > MAX_ARCHIVE_UPLOAD_BYTES:
            raise HTTPException(
                status_code=413,
                detail=f"上传归档大小超过安全上限（{MAX_ARCHIVE_UPLOAD_BYTES} 字节），已拒绝导入。",
            )
        buf.extend(chunk)
    raw = bytes(buf)
    try:
        return import_project_archive_bytes(raw)
    except ArchiveValidationError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"项目归档导入失败：{exc}") from exc
