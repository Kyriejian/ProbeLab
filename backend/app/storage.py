"""SQLite persistence for projects, conversations, messages, image jobs, and custom venues."""
from __future__ import annotations

import json
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Iterator

from .config import RUNTIME_DIR, WORKSPACES_DIR, ensure_directories, load_config

DB_PATH = RUNTIME_DIR / "deeplab.sqlite3"


def _now() -> float:
    return time.time()


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    ensure_directories()
    conn = sqlite3.connect(str(DB_PATH), timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL;")
    conn.execute("PRAGMA foreign_keys=ON;")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init_db() -> None:
    with get_conn() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS projects (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                cwd TEXT NOT NULL,
                description TEXT DEFAULT '',
                created_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS conversations (
                id TEXT PRIMARY KEY,
                project_id TEXT,
                title TEXT NOT NULL,
                workspace_mode TEXT NOT NULL DEFAULT 'focused',
                workflow_mode TEXT NOT NULL DEFAULT 'auto_pilot',
                execution_style TEXT NOT NULL DEFAULT 'auto',
                topology TEXT NOT NULL DEFAULT 'single',
                compute_target TEXT NOT NULL DEFAULT 'cpu',
                model TEXT DEFAULT '',
                cwd TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'idle',
                running_since REAL,
                metadata_json TEXT NOT NULL DEFAULT '{}',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS messages (
                id TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL,
                role TEXT NOT NULL,
                content TEXT NOT NULL DEFAULT '',
                parts_json TEXT NOT NULL DEFAULT '[]',
                metadata_json TEXT NOT NULL DEFAULT '{}',
                created_at REAL NOT NULL,
                FOREIGN KEY (conversation_id) REFERENCES conversations(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_messages_conv ON messages(conversation_id, created_at);

            CREATE TABLE IF NOT EXISTS model_cooldowns (
                pool_id TEXT PRIMARY KEY, until_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS exploration_spaces (
                project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
                revision INTEGER NOT NULL,
                space_json TEXT NOT NULL
            );

            CREATE TABLE IF NOT EXISTS exploration_schedules (
                project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
                config_json TEXT NOT NULL, next_at REAL NOT NULL, lease TEXT NOT NULL DEFAULT '',
                last_at REAL DEFAULT 0, day TEXT DEFAULT '', runs INTEGER DEFAULT 0, failures INTEGER DEFAULT 0,
                history_json TEXT NOT NULL DEFAULT '[]', active_cid TEXT NOT NULL DEFAULT ''
            );

            CREATE TABLE IF NOT EXISTS image_jobs (
                id TEXT PRIMARY KEY,
                prompt TEXT NOT NULL,
                model TEXT NOT NULL,
                size TEXT NOT NULL,
                count INTEGER NOT NULL DEFAULT 1,
                kind TEXT NOT NULL DEFAULT 'raster',
                status TEXT NOT NULL DEFAULT 'pending',
                reference_file TEXT,
                result_files_json TEXT NOT NULL DEFAULT '[]',
                error TEXT,
                metadata_json TEXT NOT NULL DEFAULT '{}',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS custom_venues (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                short_name TEXT NOT NULL,
                discipline TEXT NOT NULL,
                deadline_iso TEXT DEFAULT '',
                deadline_label TEXT DEFAULT 'TBA',
                template_format TEXT DEFAULT 'latex',
                url TEXT DEFAULT '',
                notes TEXT DEFAULT '',
                created_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS brainstorm_sessions (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL DEFAULT 'default',
                title TEXT NOT NULL,
                topic TEXT NOT NULL DEFAULT '',
                discipline TEXT NOT NULL DEFAULT '通用交叉学科',
                lens TEXT NOT NULL DEFAULT 'multi_angle',
                stage TEXT NOT NULL DEFAULT 'diverge',
                selected_direction_id TEXT NOT NULL DEFAULT '',
                directions_json TEXT NOT NULL DEFAULT '[]',
                literature_json TEXT NOT NULL DEFAULT '[]',
                messages_json TEXT NOT NULL DEFAULT '[]',
                document_md TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );
            """
        )
        # Ensure default project exists
        row = conn.execute("SELECT id FROM projects WHERE id = 'default'").fetchone()
        if not row:
            default_cwd = str((WORKSPACES_DIR / "default").resolve())
            Path(default_cwd).mkdir(parents=True, exist_ok=True)
            conn.execute(
                "INSERT INTO projects (id, name, cwd, description, created_at) VALUES (?, ?, ?, ?, ?)",
                ("default", "Default Research Lab", default_cwd, "Default scientific research workspace", _now()),
            )
        # Recover interrupted running conversations on clean startup
        conn.execute("UPDATE exploration_schedules SET lease='', active_cid='' WHERE lease<>'' OR active_cid<>''")
        interrupted = conn.execute(
            "SELECT id, parts_json, metadata_json FROM messages WHERE role='assistant' "
            "AND json_extract(metadata_json, '$.status')='running'"
        ).fetchall()
        for row in interrupted:
            parts = json.loads(row["parts_json"])
            for part in parts:
                if part.get("status") in ("running", "pending", "waiting"):
                    part["status"] = "interrupted"
                    if part.get("type") == "research_progress":
                        part["activity"] = "服务中断，等待手动恢复"
            notice = "上次运行因服务中断而停止。已保留保存过的步骤和工作区文件，可以继续追问。"
            parts.append({"id": "interrupted", "type": "text", "text": notice, "error": True})
            conn.execute(
                "UPDATE messages SET content=?, parts_json=?, metadata_json=? WHERE id=?",
                (notice, json.dumps(parts), json.dumps({**json.loads(row["metadata_json"]), "status": "interrupted"}), row["id"]),
            )
        conn.execute(
            "UPDATE conversations SET status = 'interrupted', running_since = NULL WHERE status = 'running'"
        )
        conn.execute(
            "UPDATE image_jobs SET status = 'interrupted', error = '服务重启导致任务中断，请重试。' WHERE status IN ('pending', 'running')"
        )


# ---- Projects ----

def list_projects() -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM projects ORDER BY created_at ASC").fetchall()
        return [dict(r) for r in rows]


def create_project(name: str, cwd: str | None = None, description: str = "") -> dict[str, Any]:
    pid = uuid.uuid4().hex[:12]
    if cwd and cwd.strip():
        target = Path(cwd.strip()).expanduser().resolve()
    else:
        safe_slug = "".join(ch if ch.isalnum() or ch in "-_" else "_" for ch in name.strip())[:40] or pid
        target = (WORKSPACES_DIR / f"{safe_slug}_{pid[:6]}").resolve()
    target.mkdir(parents=True, exist_ok=True)
    now = _now()
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO projects (id, name, cwd, description, created_at) VALUES (?, ?, ?, ?, ?)",
            (pid, name.strip() or f"Project {pid[:6]}", str(target), description.strip(), now),
        )
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (pid,)).fetchone()
        return dict(row)


def get_project(project_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        return dict(row) if row else None


def update_project(project_id: str, name: str | None = None, description: str | None = None) -> dict[str, Any] | None:
    updates: list[str] = []
    params: list[Any] = []
    if name is not None:
        cleaned = name.strip()
        if not cleaned:
            raise ValueError("项目名称不能为空。")
        updates.append("name = ?")
        params.append(cleaned[:80])
    if description is not None:
        updates.append("description = ?")
        params.append(description.strip()[:500])
    if not updates:
        return get_project(project_id)
    params.append(project_id)
    with get_conn() as conn:
        conn.execute(f"UPDATE projects SET {', '.join(updates)} WHERE id = ?", params)
        row = conn.execute("SELECT * FROM projects WHERE id = ?", (project_id,)).fetchone()
        return dict(row) if row else None


# ---- Conversations ----

def _conv_dict(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    d["metadata"] = json.loads(d.pop("metadata_json", "{}") or "{}")
    return d


def list_conversations(project_id: str | None = None, search: str = "") -> list[dict[str, Any]]:
    with get_conn() as conn:
        query = "SELECT * FROM conversations WHERE 1=1"
        params: list[Any] = []
        if project_id:
            query += " AND project_id = ?"
            params.append(project_id)
        if search.strip():
            query += " AND title LIKE ?"
            params.append(f"%{search.strip()}%")
        query += " ORDER BY updated_at DESC LIMIT 200"
        rows = conn.execute(query, params).fetchall()
        return [_conv_dict(r) for r in rows]


def create_conversation(
    title: str = "未命名科研任务",
    project_id: str = "default",
    workspace_mode: str = "focused",
    workflow_mode: str = "auto_pilot",
    execution_style: str = "auto",
    topology: str = "single",
    compute_target: str = "cpu",
    model: str = "",
    cwd: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    cid = uuid.uuid4().hex
    proj = get_project(project_id) if project_id else None
    if cwd and cwd.strip():
        work_dir = Path(cwd.strip()).expanduser().resolve()
    elif project_id == "default":
        work_dir = Path(load_config().default_workspace).expanduser().resolve() / f"task_{cid[:8]}"
    elif proj:
        work_dir = Path(proj["cwd"]) / f"task_{cid[:8]}"
    else:
        work_dir = WORKSPACES_DIR / "default" / f"task_{cid[:8]}"
    work_dir.mkdir(parents=True, exist_ok=True)
    now = _now()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO conversations
            (id, project_id, title, workspace_mode, workflow_mode, execution_style,
             topology, compute_target, model, cwd, status, running_since, metadata_json,
             created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'idle', NULL, ?, ?, ?)
            """,
            (
                cid,
                project_id or "default",
                title[:120],
                workspace_mode,
                workflow_mode,
                execution_style,
                topology,
                compute_target,
                model,
                str(work_dir),
                json.dumps(metadata or {}, ensure_ascii=False),
                now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM conversations WHERE id = ?", (cid,)).fetchone()
        return _conv_dict(row)


def get_conversation(conversation_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
        return _conv_dict(row) if row else None


def update_conversation(conversation_id: str, **fields: Any) -> dict[str, Any] | None:
    allowed = {
        "title",
        "workspace_mode",
        "workflow_mode",
        "execution_style",
        "topology",
        "compute_target",
        "model",
        "status",
        "running_since",
        "metadata",
    }
    updates: list[str] = []
    params: list[Any] = []
    for key, val in fields.items():
        if key not in allowed:
            continue
        if key == "metadata":
            updates.append("metadata_json = ?")
            params.append(json.dumps(val or {}, ensure_ascii=False))
        else:
            updates.append(f"{key} = ?")
            params.append(val)
    if not updates:
        return get_conversation(conversation_id)
    updates.append("updated_at = ?")
    params.append(_now())
    params.append(conversation_id)
    with get_conn() as conn:
        conn.execute(f"UPDATE conversations SET {', '.join(updates)} WHERE id = ?", params)
        row = conn.execute("SELECT * FROM conversations WHERE id = ?", (conversation_id,)).fetchone()
        return _conv_dict(row) if row else None


def delete_conversations(conversation_ids: list[str]) -> int:
    if not conversation_ids:
        return 0
    placeholders = ",".join("?" for _ in conversation_ids)
    with get_conn() as conn:
        cur = conn.execute(f"DELETE FROM conversations WHERE id IN ({placeholders})", conversation_ids)
        return cur.rowcount


# ---- Messages ----

def _msg_dict(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    d["parts"] = json.loads(d.pop("parts_json", "[]") or "[]")
    d["metadata"] = json.loads(d.pop("metadata_json", "{}") or "{}")
    return d


def list_messages(conversation_id: str) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM messages WHERE conversation_id = ? ORDER BY created_at ASC, rowid ASC",
            (conversation_id,),
        ).fetchall()
        return [_msg_dict(r) for r in rows]


def add_message(
    conversation_id: str,
    role: str,
    content: str = "",
    parts: list[dict[str, Any]] | None = None,
    metadata: dict[str, Any] | None = None,
    message_id: str | None = None,
) -> dict[str, Any]:
    mid = message_id or uuid.uuid4().hex
    now = _now()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO messages (id, conversation_id, role, content, parts_json, metadata_json, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?)
            """,
            (
                mid,
                conversation_id,
                role,
                content,
                json.dumps(parts or [], ensure_ascii=False),
                json.dumps(metadata or {}, ensure_ascii=False),
                now,
            ),
        )
        conn.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now, conversation_id))
        row = conn.execute("SELECT * FROM messages WHERE id = ?", (mid,)).fetchone()
        return _msg_dict(row)


def update_message(
    message_id: str,
    content: str | None = None,
    parts: list[dict[str, Any]] | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any] | None:
    updates: list[str] = []
    params: list[Any] = []
    if content is not None:
        updates.append("content = ?")
        params.append(content)
    if parts is not None:
        updates.append("parts_json = ?")
        params.append(json.dumps(parts, ensure_ascii=False))
    if metadata is not None:
        updates.append("metadata_json = ?")
        params.append(json.dumps(metadata, ensure_ascii=False))
    if not updates:
        return None
    params.append(message_id)
    with get_conn() as conn:
        conn.execute(f"UPDATE messages SET {', '.join(updates)} WHERE id = ?", params)
        row = conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
        return _msg_dict(row) if row else None


# ---- Image Jobs ----

def _job_dict(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    d["result_files"] = json.loads(d.pop("result_files_json", "[]") or "[]")
    d["metadata"] = json.loads(d.pop("metadata_json", "{}") or "{}")
    return d


def create_image_job(
    prompt: str,
    model: str,
    size: str = "1024x1024",
    count: int = 1,
    kind: str = "raster",
    reference_file: str | None = None,
    metadata: dict[str, Any] | None = None,
) -> dict[str, Any]:
    jid = uuid.uuid4().hex[:16]
    now = _now()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO image_jobs
            (id, prompt, model, size, count, kind, status, reference_file, result_files_json, error, metadata_json, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, 'pending', ?, '[]', NULL, ?, ?, ?)
            """,
            (jid, prompt, model, size, count, kind, reference_file, json.dumps(metadata or {}, ensure_ascii=False), now, now),
        )
        row = conn.execute("SELECT * FROM image_jobs WHERE id = ?", (jid,)).fetchone()
        return _job_dict(row)


def update_image_job(job_id: str, **fields: Any) -> dict[str, Any] | None:
    allowed = {"status", "result_files", "error", "metadata", "kind"}
    updates: list[str] = []
    params: list[Any] = []
    for key, val in fields.items():
        if key not in allowed:
            continue
        if key == "result_files":
            updates.append("result_files_json = ?")
            params.append(json.dumps(val or [], ensure_ascii=False))
        elif key == "metadata":
            updates.append("metadata_json = ?")
            params.append(json.dumps(val or {}, ensure_ascii=False))
        else:
            updates.append(f"{key} = ?")
            params.append(val)
    if not updates:
        return get_image_job(job_id)
    updates.append("updated_at = ?")
    params.append(_now())
    params.append(job_id)
    with get_conn() as conn:
        conn.execute(f"UPDATE image_jobs SET {', '.join(updates)} WHERE id = ?", params)
        row = conn.execute("SELECT * FROM image_jobs WHERE id = ?", (job_id,)).fetchone()
        return _job_dict(row) if row else None


def get_image_job(job_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM image_jobs WHERE id = ?", (job_id,)).fetchone()
        return _job_dict(row) if row else None


def list_image_jobs(limit: int = 100) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM image_jobs ORDER BY created_at DESC LIMIT ?", (limit,)
        ).fetchall()
        return [_job_dict(r) for r in rows]


def delete_image_job(job_id: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM image_jobs WHERE id = ?", (job_id,))
        return cur.rowcount > 0


# ---- Custom Venues ----

def list_custom_venues() -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM custom_venues ORDER BY created_at DESC").fetchall()
        return [dict(r) for r in rows]


def add_custom_venue(
    name: str,
    short_name: str,
    discipline: str,
    deadline_iso: str = "",
    deadline_label: str = "TBA",
    template_format: str = "latex",
    url: str = "",
    notes: str = "",
) -> dict[str, Any]:
    vid = "custom-" + uuid.uuid4().hex[:8]
    now = _now()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO custom_venues
            (id, name, short_name, discipline, deadline_iso, deadline_label, template_format, url, notes, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (vid, name, short_name, discipline, deadline_iso, deadline_label, template_format, url, notes, now),
        )
        row = conn.execute("SELECT * FROM custom_venues WHERE id = ?", (vid,)).fetchone()
        return dict(row)
