"""SQLite persistence for projects, conversations, messages, image jobs, and custom venues."""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import logging
import math
import random
import re
import sqlite3
import time
import uuid
from contextlib import contextmanager
from pathlib import Path
from typing import Any, Callable, Iterator, TypeVar

from .config import RUNTIME_DIR, WORKSPACES_DIR, ensure_directories, load_config

logger = logging.getLogger(__name__)
T = TypeVar("T")

DB_PATH = RUNTIME_DIR / "deeplab.sqlite3"
SCHEMA_VERSION = "9.0"
MAX_PROJECT_PAPERS_LIMIT = 10000
SQLITE_BUSY_TIMEOUT_MS = 15000


class SprintCommitConflictError(ValueError):
    """Raised when an atomic sprint evaluation commit conflicts with newer state."""


def compute_contract_hash(contract_id: str, version: int, criteria: list[dict[str, Any]]) -> str:
    norm = [
        {
            "id": str(c.get("id") or f"c{idx + 1}").strip(),
            "label": str(c.get("label") or "").strip(),
            "check": str(c.get("check") or "").strip(),
            "threshold": str(c.get("threshold") or "").strip(),
            "required": bool(c.get("required", True)),
        }
        for idx, c in enumerate(criteria or [])
        if isinstance(c, dict)
    ]
    payload = json.dumps(
        {"id": str(contract_id or ""), "version": int(version or 1), "criteria": norm},
        sort_keys=True,
        ensure_ascii=False,
    )
    return hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]


def _now() -> float:
    return time.time()


def run_with_busy_retry(
    fn: Callable[[], T],
    max_retries: int = 8,
    *,
    base_delay: float = 0.015,
    max_delay: float = 0.25,
) -> T:
    """Execute ``fn`` with jittered exponential backoff on transient SQLite lock/busy errors."""
    retries = max(0, int(max_retries))
    for attempt in range(retries + 1):
        try:
            return fn()
        except sqlite3.OperationalError as exc:
            msg = str(exc).lower()
            if ("locked" in msg or "busy" in msg) and attempt < retries:
                delay = min(max_delay, base_delay * (2 ** attempt))
                jitter = random.uniform(0.0, delay * 0.35)
                time.sleep(delay + jitter)
                continue
            raise
    raise RuntimeError("Unreachable SQLite busy-retry loop exit")


@contextmanager
def get_conn() -> Iterator[sqlite3.Connection]:
    ensure_directories()
    conn = sqlite3.connect(str(DB_PATH), timeout=30.0, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute(f"PRAGMA busy_timeout={SQLITE_BUSY_TIMEOUT_MS};")
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        yield conn
        conn.commit()
    except BaseException:
        try:
            conn.rollback()
        except sqlite3.Error as rb_exc:
            logger.debug("SQLite rollback skipped after connection error: %s", rb_exc)
        raise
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

            CREATE TABLE IF NOT EXISTS paper_projects (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL DEFAULT 'default',
                title TEXT NOT NULL,
                venue_id TEXT NOT NULL DEFAULT 'acl-2027-arr',
                authors TEXT NOT NULL DEFAULT 'Anonymous Submission',
                abstract_notes TEXT NOT NULL DEFAULT '',
                action TEXT NOT NULL DEFAULT 'draft',
                two_column INTEGER NOT NULL DEFAULT 1,
                manuscript_tex TEXT NOT NULL DEFAULT '',
                references_bib TEXT NOT NULL DEFAULT '',
                sections_json TEXT NOT NULL DEFAULT '{}',
                review_report_json TEXT NOT NULL DEFAULT '{}',
                bib_report_json TEXT NOT NULL DEFAULT '{}',
                linked_conversation_id TEXT NOT NULL DEFAULT '',
                cwd TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS paper_figures (
                id TEXT PRIMARY KEY,
                paper_id TEXT NOT NULL,
                order_index INTEGER NOT NULL DEFAULT 1,
                label TEXT NOT NULL,
                title TEXT NOT NULL DEFAULT '',
                file_path TEXT NOT NULL,
                preview_path TEXT NOT NULL DEFAULT '',
                file_kind TEXT NOT NULL DEFAULT 'png',
                width_px INTEGER NOT NULL DEFAULT 0,
                height_px INTEGER NOT NULL DEFAULT 0,
                dpi INTEGER NOT NULL DEFAULT 0,
                layout_span TEXT NOT NULL DEFAULT 'single',
                width_spec TEXT NOT NULL DEFAULT '0.96\\linewidth',
                subfigures_json TEXT NOT NULL DEFAULT '[]',
                caption TEXT NOT NULL DEFAULT '',
                key_findings_json TEXT NOT NULL DEFAULT '[]',
                data_file_path TEXT NOT NULL DEFAULT '',
                data_summary_json TEXT NOT NULL DEFAULT '{}',
                vision_analysis_json TEXT NOT NULL DEFAULT '{}',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                FOREIGN KEY (paper_id) REFERENCES paper_projects(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_paper_figures_paper ON paper_figures(paper_id, order_index);

            CREATE TABLE IF NOT EXISTS project_pipelines (
                project_id TEXT PRIMARY KEY REFERENCES projects(id) ON DELETE CASCADE,
                goal TEXT NOT NULL DEFAULT '',
                target_venue_id TEXT NOT NULL DEFAULT '',
                auto_inject_knowledge INTEGER NOT NULL DEFAULT 1,
                stage_overrides_json TEXT NOT NULL DEFAULT '{}',
                checklist_json TEXT NOT NULL DEFAULT '[]',
                last_metabolized_at REAL NOT NULL DEFAULT 0,
                updated_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS knowledge_cards (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL DEFAULT 'default',
                card_type TEXT NOT NULL DEFAULT 'verified_finding',
                title TEXT NOT NULL,
                summary TEXT NOT NULL DEFAULT '',
                evidence TEXT NOT NULL DEFAULT '',
                avoid_rule TEXT NOT NULL DEFAULT '',
                doi_or_ref TEXT NOT NULL DEFAULT '',
                source_type TEXT NOT NULL DEFAULT 'manual',
                source_id TEXT NOT NULL DEFAULT '',
                source_label TEXT NOT NULL DEFAULT '',
                confidence REAL NOT NULL DEFAULT 0.8,
                status TEXT NOT NULL DEFAULT 'active',
                pinned INTEGER NOT NULL DEFAULT 0,
                tags_json TEXT NOT NULL DEFAULT '[]',
                metrics_json TEXT NOT NULL DEFAULT '[]',
                fingerprint TEXT NOT NULL DEFAULT '',
                superseded_by TEXT NOT NULL DEFAULT '',
                verification_source TEXT NOT NULL DEFAULT '',
                review_state TEXT NOT NULL DEFAULT '',
                reviewed_by TEXT NOT NULL DEFAULT '',
                reviewed_at REAL NOT NULL DEFAULT 0,
                review_note TEXT NOT NULL DEFAULT '',
                review_history_json TEXT NOT NULL DEFAULT '[]',
                revision INTEGER NOT NULL DEFAULT 1,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_knowledge_project ON knowledge_cards(project_id, status, pinned, updated_at);

            CREATE TABLE IF NOT EXISTS research_boards (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL DEFAULT 'default',
                title TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                auto_run INTEGER NOT NULL DEFAULT 0,
                max_parallel INTEGER NOT NULL DEFAULT 2,
                default_runtime_kind TEXT NOT NULL DEFAULT 'native',
                default_engine_id TEXT NOT NULL DEFAULT 'primary',
                source_plan_id TEXT NOT NULL DEFAULT '',
                source_plan_version INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS board_cards (
                id TEXT PRIMARY KEY,
                board_id TEXT NOT NULL,
                title TEXT NOT NULL,
                brief TEXT NOT NULL DEFAULT '',
                column_status TEXT NOT NULL DEFAULT 'todo',
                runtime_kind TEXT NOT NULL DEFAULT 'native',
                engine_id TEXT NOT NULL DEFAULT 'primary',
                model TEXT NOT NULL DEFAULT '',
                effort TEXT NOT NULL DEFAULT 'high',
                isolated INTEGER NOT NULL DEFAULT 0,
                conversation_id TEXT NOT NULL DEFAULT '',
                last_summary TEXT NOT NULL DEFAULT '',
                order_index INTEGER NOT NULL DEFAULT 0,
                source_kind TEXT NOT NULL DEFAULT 'manual',
                plan_id TEXT NOT NULL DEFAULT '',
                plan_block_id TEXT NOT NULL DEFAULT '',
                plan_version INTEGER NOT NULL DEFAULT 0,
                depends_on_json TEXT NOT NULL DEFAULT '[]',
                requires_review INTEGER NOT NULL DEFAULT 0,
                active_run_id TEXT NOT NULL DEFAULT '',
                active_assistant_message_id TEXT NOT NULL DEFAULT '',
                completed_message_id TEXT NOT NULL DEFAULT '',
                pre_run_status TEXT NOT NULL DEFAULT '',
                last_run_status TEXT NOT NULL DEFAULT '',
                last_run_error TEXT NOT NULL DEFAULT '',
                review_notes TEXT NOT NULL DEFAULT '',
                revision INTEGER NOT NULL DEFAULT 1,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                FOREIGN KEY (board_id) REFERENCES research_boards(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_board_cards_board ON board_cards(board_id, column_status, order_index);

            CREATE TABLE IF NOT EXISTS project_dispatch_leases (
                lease_key TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                board_id TEXT NOT NULL DEFAULT '',
                card_id TEXT NOT NULL DEFAULT '',
                plan_id TEXT NOT NULL DEFAULT '',
                block_id TEXT NOT NULL DEFAULT '',
                conversation_id TEXT NOT NULL DEFAULT '',
                run_id TEXT NOT NULL DEFAULT '',
                assistant_message_id TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'reserved',
                expires_at REAL NOT NULL DEFAULT 0,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_dispatch_leases_project ON project_dispatch_leases(project_id, status);

            CREATE TABLE IF NOT EXISTS research_missions (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL DEFAULT 'default',
                title TEXT NOT NULL,
                objective TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'active',
                generator_runtime_kind TEXT NOT NULL DEFAULT 'native',
                generator_engine_id TEXT NOT NULL DEFAULT 'primary',
                evaluator_runtime_kind TEXT NOT NULL DEFAULT 'native',
                evaluator_engine_id TEXT NOT NULL DEFAULT 'primary',
                shared_summary TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS mission_sprints (
                id TEXT PRIMARY KEY,
                mission_id TEXT NOT NULL,
                sprint_number INTEGER NOT NULL DEFAULT 1,
                title TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'pending',
                generator_conversation_id TEXT NOT NULL DEFAULT '',
                evaluator_conversation_id TEXT NOT NULL DEFAULT '',
                attempt_count INTEGER NOT NULL DEFAULT 0,
                max_attempts INTEGER NOT NULL DEFAULT 3,
                latest_attempt_id TEXT NOT NULL DEFAULT '',
                passed_attempt_id TEXT NOT NULL DEFAULT '',
                passed_evaluation_id TEXT NOT NULL DEFAULT '',
                passed_contract_hash TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                FOREIGN KEY (mission_id) REFERENCES research_missions(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_mission_sprints_mission ON mission_sprints(mission_id, sprint_number);

            CREATE TABLE IF NOT EXISTS sprint_contracts (
                id TEXT PRIMARY KEY,
                sprint_id TEXT NOT NULL,
                version INTEGER NOT NULL DEFAULT 1,
                revision INTEGER NOT NULL DEFAULT 1,
                contract_hash TEXT NOT NULL DEFAULT '',
                criteria_json TEXT NOT NULL DEFAULT '[]',
                negotiation_log_json TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'draft',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                FOREIGN KEY (sprint_id) REFERENCES mission_sprints(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS sprint_attempts (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL DEFAULT 'default',
                mission_id TEXT NOT NULL,
                sprint_id TEXT NOT NULL,
                attempt_number INTEGER NOT NULL DEFAULT 1,
                contract_id TEXT NOT NULL DEFAULT '',
                contract_version INTEGER NOT NULL DEFAULT 1,
                contract_revision INTEGER NOT NULL DEFAULT 1,
                contract_hash TEXT NOT NULL DEFAULT '',
                contract_snapshot_json TEXT NOT NULL DEFAULT '{}',
                conversation_id TEXT NOT NULL DEFAULT '',
                run_id TEXT NOT NULL DEFAULT '',
                user_message_id TEXT NOT NULL DEFAULT '',
                assistant_message_id TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'launching',
                error_detail TEXT NOT NULL DEFAULT '',
                result_summary TEXT NOT NULL DEFAULT '',
                artifacts_json TEXT NOT NULL DEFAULT '[]',
                workspace_baseline_json TEXT NOT NULL DEFAULT '{}',
                extra_instruction TEXT NOT NULL DEFAULT '',
                started_at REAL NOT NULL DEFAULT 0,
                finished_at REAL NOT NULL DEFAULT 0,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL,
                FOREIGN KEY (sprint_id) REFERENCES mission_sprints(id) ON DELETE CASCADE
            );

            CREATE INDEX IF NOT EXISTS idx_sprint_attempts_sprint ON sprint_attempts(sprint_id, attempt_number);

            CREATE TABLE IF NOT EXISTS sprint_evaluations (
                id TEXT PRIMARY KEY,
                sprint_id TEXT NOT NULL,
                contract_id TEXT NOT NULL,
                attempt_number INTEGER NOT NULL DEFAULT 1,
                attempt_id TEXT NOT NULL DEFAULT '',
                contract_version INTEGER NOT NULL DEFAULT 1,
                contract_revision INTEGER NOT NULL DEFAULT 1,
                contract_hash TEXT NOT NULL DEFAULT '',
                contract_snapshot_json TEXT NOT NULL DEFAULT '{}',
                generator_conversation_id TEXT NOT NULL DEFAULT '',
                evaluator_conversation_id TEXT NOT NULL DEFAULT '',
                run_id TEXT NOT NULL DEFAULT '',
                assistant_message_id TEXT NOT NULL DEFAULT '',
                artifacts_json TEXT NOT NULL DEFAULT '[]',
                grades_json TEXT NOT NULL DEFAULT '[]',
                overall_score REAL NOT NULL DEFAULT 0.0,
                overall_passed INTEGER NOT NULL DEFAULT 0,
                feedback_summary TEXT NOT NULL DEFAULT '',
                evaluator_mode TEXT NOT NULL DEFAULT 'deterministic_audit',
                created_at REAL NOT NULL,
                FOREIGN KEY (sprint_id) REFERENCES mission_sprints(id) ON DELETE CASCADE,
                FOREIGN KEY (contract_id) REFERENCES sprint_contracts(id) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS research_plans (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL DEFAULT 'default',
                conversation_id TEXT NOT NULL DEFAULT '',
                title TEXT NOT NULL,
                goal TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'draft',
                version INTEGER NOT NULL DEFAULT 1,
                plan_md TEXT NOT NULL DEFAULT '',
                blocks_json TEXT NOT NULL DEFAULT '[]',
                annotations_json TEXT NOT NULL DEFAULT '[]',
                revisions_json TEXT NOT NULL DEFAULT '[]',
                disk_dir TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_research_plans_project ON research_plans(project_id, updated_at);

            CREATE TABLE IF NOT EXISTS mcp_servers (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                transport TEXT NOT NULL DEFAULT 'stdio',
                command TEXT NOT NULL DEFAULT '',
                args_json TEXT NOT NULL DEFAULT '[]',
                url TEXT NOT NULL DEFAULT '',
                headers_json TEXT NOT NULL DEFAULT '{}',
                env_json TEXT NOT NULL DEFAULT '{}',
                enabled INTEGER NOT NULL DEFAULT 1,
                status TEXT NOT NULL DEFAULT 'disconnected',
                tools_json TEXT NOT NULL DEFAULT '[]',
                last_error TEXT NOT NULL DEFAULT '',
                last_connected_at REAL NOT NULL DEFAULT 0,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS secrets_vault (
                name TEXT PRIMARY KEY,
                encrypted_value TEXT NOT NULL,
                note TEXT NOT NULL DEFAULT '',
                inject_env INTEGER NOT NULL DEFAULT 1,
                scope TEXT NOT NULL DEFAULT 'all',
                value_length INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS usage_logs (
                id TEXT PRIMARY KEY,
                source TEXT NOT NULL DEFAULT 'native',
                provider TEXT NOT NULL DEFAULT 'openai',
                model TEXT NOT NULL DEFAULT '',
                purpose TEXT NOT NULL DEFAULT 'chat',
                conversation_id TEXT NOT NULL DEFAULT '',
                project_id TEXT NOT NULL DEFAULT 'default',
                prompt_tokens INTEGER NOT NULL DEFAULT 0,
                completion_tokens INTEGER NOT NULL DEFAULT 0,
                total_tokens INTEGER NOT NULL DEFAULT 0,
                estimated_cost_usd REAL NOT NULL DEFAULT 0.0,
                latency_ms INTEGER NOT NULL DEFAULT 0,
                masked_count INTEGER NOT NULL DEFAULT 0,
                is_local INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_usage_logs_created ON usage_logs(created_at);

            CREATE TABLE IF NOT EXISTS lifecycle_hooks (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                event TEXT NOT NULL,
                command TEXT NOT NULL,
                matcher TEXT NOT NULL DEFAULT '',
                timeout_sec INTEGER NOT NULL DEFAULT 20,
                enabled INTEGER NOT NULL DEFAULT 1,
                fail_open INTEGER NOT NULL DEFAULT 1,
                last_status TEXT NOT NULL DEFAULT '',
                last_output TEXT NOT NULL DEFAULT '',
                last_run_at REAL NOT NULL DEFAULT 0,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );

            CREATE TABLE IF NOT EXISTS replication_runs (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL DEFAULT 'default',
                conversation_id TEXT NOT NULL DEFAULT '',
                assistant_message_id TEXT NOT NULL DEFAULT '',
                source_run_id TEXT NOT NULL DEFAULT '',
                method TEXT NOT NULL DEFAULT '',
                effective_method TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'partial',
                offline_cache INTEGER NOT NULL DEFAULT 0,
                paper_ref TEXT NOT NULL DEFAULT '',
                paper_sha256 TEXT NOT NULL DEFAULT '',
                data_ref TEXT NOT NULL DEFAULT '',
                data_sha256 TEXT NOT NULL DEFAULT '',
                folder TEXT NOT NULL DEFAULT '',
                run_folder TEXT NOT NULL DEFAULT '',
                record_json TEXT NOT NULL DEFAULT '{}',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_replication_runs_project
                ON replication_runs(project_id, created_at DESC);

            CREATE INDEX IF NOT EXISTS idx_replication_runs_source
                ON replication_runs(project_id, source_run_id);

            CREATE TABLE IF NOT EXISTS project_papers (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                title TEXT NOT NULL DEFAULT '',
                authors_json TEXT NOT NULL DEFAULT '[]',
                year INTEGER,
                journal TEXT NOT NULL DEFAULT '',
                doi TEXT NOT NULL DEFAULT '',
                arxiv_id TEXT NOT NULL DEFAULT '',
                pmid TEXT NOT NULL DEFAULT '',
                openalex_id TEXT NOT NULL DEFAULT '',
                abstract TEXT NOT NULL DEFAULT '',
                cited_by_count INTEGER,
                oa_pdf_url TEXT NOT NULL DEFAULT '',
                local_pdf_path TEXT NOT NULL DEFAULT '',
                source_type TEXT NOT NULL DEFAULT 'search',
                fulltext_status TEXT NOT NULL DEFAULT 'none',
                page_count INTEGER NOT NULL DEFAULT 0,
                chunk_count INTEGER NOT NULL DEFAULT 0,
                bibtex_key TEXT NOT NULL DEFAULT '',
                tags_json TEXT NOT NULL DEFAULT '[]',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_project_papers_project
                ON project_papers(project_id, updated_at DESC);
            CREATE INDEX IF NOT EXISTS idx_project_papers_doi
                ON project_papers(project_id, doi);

            CREATE TABLE IF NOT EXISTS paper_chunks (
                id TEXT PRIMARY KEY,
                paper_id TEXT NOT NULL REFERENCES project_papers(id) ON DELETE CASCADE,
                project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                page_number INTEGER NOT NULL DEFAULT 0,
                chunk_index INTEGER NOT NULL DEFAULT 0,
                section TEXT NOT NULL DEFAULT '',
                source_scope TEXT NOT NULL DEFAULT 'fulltext',
                text TEXT NOT NULL DEFAULT '',
                char_start INTEGER NOT NULL DEFAULT 0,
                char_end INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_paper_chunks_paper
                ON paper_chunks(project_id, paper_id, page_number, chunk_index);

            CREATE TABLE IF NOT EXISTS literature_matrices (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL REFERENCES projects(id) ON DELETE CASCADE,
                title TEXT NOT NULL DEFAULT '',
                columns_json TEXT NOT NULL DEFAULT '[]',
                rows_json TEXT NOT NULL DEFAULT '[]',
                verification_summary_json TEXT NOT NULL DEFAULT '{}',
                extraction_mode TEXT NOT NULL DEFAULT 'requires_model',
                created_at REAL NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_literature_matrices_project
                ON literature_matrices(project_id, created_at DESC);

            CREATE TABLE IF NOT EXISTS research_hypotheses (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                title TEXT NOT NULL,
                gap_summary TEXT DEFAULT '',
                hypothesis_statement TEXT NOT NULL,
                mechanism_rationale TEXT DEFAULT '',
                evidence_anchors_json TEXT DEFAULT '[]',
                novelty_verdict TEXT DEFAULT 'unchecked',
                precedent_check_json TEXT DEFAULT 'null',
                feasibility_json TEXT DEFAULT '{}',
                falsification_test_json TEXT DEFAULT '{}',
                review_history_json TEXT DEFAULT '[]',
                pairwise_wins INTEGER DEFAULT 0,
                pairwise_losses INTEGER DEFAULT 0,
                status TEXT DEFAULT 'draft',
                source_mode TEXT DEFAULT 'llm_library_grounded',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_research_hypotheses_project
                ON research_hypotheses(project_id, updated_at DESC);

            CREATE TABLE IF NOT EXISTS precedent_checks (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL,
                hypothesis_id TEXT DEFAULT '',
                idea_text TEXT NOT NULL,
                title TEXT DEFAULT '',
                novelty_verdict TEXT NOT NULL,
                verdict_label TEXT DEFAULT '',
                queries_json TEXT DEFAULT '[]',
                precedents_json TEXT DEFAULT '[]',
                summary_json TEXT DEFAULT '{}',
                mode TEXT DEFAULT 'deterministic_retrieval',
                created_at REAL NOT NULL
            );

            CREATE INDEX IF NOT EXISTS idx_precedent_checks_project
                ON precedent_checks(project_id, created_at DESC);
            CREATE INDEX IF NOT EXISTS idx_precedent_checks_hypothesis
                ON precedent_checks(project_id, hypothesis_id, created_at DESC);

            CREATE TABLE IF NOT EXISTS schema_meta (
                key TEXT PRIMARY KEY,
                value TEXT,
                updated_at TEXT
            );
            """
        )
        _ensure_literature_fts(conn)
        # Idempotent, non-destructive migrations for knowledge_cards, missions & research boards
        _migrate_knowledge_cards_schema(conn)
        _migrate_missions_schema(conn)
        _migrate_boards_schema(conn)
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
        from .crystals import init_crystals_table
        init_crystals_table(conn)
        from .db import analysis_lineage, pdf_citations_jobs
        analysis_lineage.init_analysis_lineage_tables(conn)
        pdf_citations_jobs.ensure_r8_schema(conn)
        now_iso = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        conn.execute(
            """
            INSERT INTO schema_meta (key, value, updated_at)
            VALUES (?, ?, ?)
            ON CONFLICT(key) DO UPDATE SET
                value = excluded.value,
                updated_at = excluded.updated_at
            """,
            ("schema_version", SCHEMA_VERSION, now_iso),
        )


def get_schema_meta(key: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute(
            "SELECT key, value, updated_at FROM schema_meta WHERE key = ?",
            (str(key),),
        ).fetchone()
        return dict(row) if row else None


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
        "project_id",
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
            cur = get_conversation(conversation_id)
            merged_meta = dict((cur or {}).get("metadata") or {})
            if isinstance(val, dict):
                merged_meta.update(val)
            updates.append("metadata_json = ?")
            params.append(json.dumps(merged_meta, ensure_ascii=False))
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


def get_message(message_id: str) -> dict[str, Any] | None:
    if not message_id:
        return None
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM messages WHERE id = ?", (message_id,)).fetchone()
        return _msg_dict(row) if row else None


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
    parts_json = json.dumps(parts or [], ensure_ascii=False)
    meta_json = json.dumps(metadata or {}, ensure_ascii=False)

    def _op() -> dict[str, Any]:
        with get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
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
                    parts_json,
                    meta_json,
                    now,
                ),
            )
            conn.execute("UPDATE conversations SET updated_at = ? WHERE id = ?", (now, conversation_id))
            row = conn.execute("SELECT * FROM messages WHERE id = ?", (mid,)).fetchone()
            return _msg_dict(row)

    return run_with_busy_retry(_op)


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


# ---- Paper Studio 2.0 Projects & Figures ----

def _paper_dict(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    d["two_column"] = bool(d.get("two_column"))
    d["sections"] = json.loads(d.pop("sections_json", "{}") or "{}")
    d["review_report"] = json.loads(d.pop("review_report_json", "{}") or "{}")
    d["bib_report"] = json.loads(d.pop("bib_report_json", "{}") or "{}")
    return d


def _figure_dict(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    d["subfigures"] = json.loads(d.pop("subfigures_json", "[]") or "[]")
    d["key_findings"] = json.loads(d.pop("key_findings_json", "[]") or "[]")
    d["data_summary"] = json.loads(d.pop("data_summary_json", "{}") or "{}")
    d["vision_analysis"] = json.loads(d.pop("vision_analysis_json", "{}") or "{}")
    return d


def create_paper_project(
    *,
    title: str,
    project_id: str = "default",
    venue_id: str = "acl-2027-arr",
    authors: str = "Anonymous Submission",
    abstract_notes: str = "",
    action: str = "draft",
    two_column: bool = True,
    manuscript_tex: str = "",
    references_bib: str = "",
    sections: dict[str, Any] | None = None,
) -> dict[str, Any]:
    pid = "paper_" + uuid.uuid4().hex[:10]
    now = _now()
    proj = get_project(project_id)
    base_dir = Path(proj["cwd"]) if proj else (WORKSPACES_DIR / "default")
    cwd = (base_dir / "paper_studio" / pid).resolve()
    (cwd / "figures").mkdir(parents=True, exist_ok=True)
    (cwd / "data").mkdir(parents=True, exist_ok=True)
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO paper_projects
            (id, project_id, title, venue_id, authors, abstract_notes, action, two_column,
             manuscript_tex, references_bib, sections_json, review_report_json, bib_report_json,
             linked_conversation_id, cwd, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '{}', '{}', '', ?, ?, ?)
            """,
            (
                pid,
                project_id or "default",
                title.strip() or "Untitled Manuscript",
                venue_id,
                authors or "Anonymous Submission",
                abstract_notes or "",
                action if action in {"draft", "adapt"} else "draft",
                1 if two_column else 0,
                manuscript_tex,
                references_bib,
                json.dumps(sections or {}, ensure_ascii=False),
                str(cwd),
                now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM paper_projects WHERE id = ?", (pid,)).fetchone()
        return _paper_dict(row)


def list_paper_projects(project_id: str | None = None) -> list[dict[str, Any]]:
    with get_conn() as conn:
        if project_id and project_id != "all":
            rows = conn.execute(
                "SELECT * FROM paper_projects WHERE project_id = ? ORDER BY updated_at DESC",
                (project_id,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM paper_projects ORDER BY updated_at DESC").fetchall()
        out = []
        for r in rows:
            item = _paper_dict(r)
            cnt = conn.execute("SELECT COUNT(*) FROM paper_figures WHERE paper_id = ?", (item["id"],)).fetchone()[0]
            item["figure_count"] = int(cnt)
            out.append(item)
        return out


def get_paper_project(paper_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM paper_projects WHERE id = ?", (paper_id,)).fetchone()
        if not row:
            return None
        item = _paper_dict(row)
        fig_rows = conn.execute(
            "SELECT * FROM paper_figures WHERE paper_id = ? ORDER BY order_index ASC, created_at ASC",
            (paper_id,),
        ).fetchall()
        item["figures"] = [_figure_dict(fr) for fr in fig_rows]
        item["figure_count"] = len(item["figures"])
        return item


def update_paper_project(paper_id: str, **fields: Any) -> dict[str, Any] | None:
    allowed = {
        "title",
        "venue_id",
        "authors",
        "abstract_notes",
        "action",
        "two_column",
        "manuscript_tex",
        "references_bib",
        "sections",
        "review_report",
        "bib_report",
        "linked_conversation_id",
    }
    updates: list[str] = []
    params: list[Any] = []
    for key, val in fields.items():
        if key not in allowed:
            continue
        if key in {"sections", "review_report", "bib_report"}:
            updates.append(f"{key}_json = ?")
            params.append(json.dumps(val or {}, ensure_ascii=False))
        elif key == "two_column":
            updates.append("two_column = ?")
            params.append(1 if val else 0)
        else:
            updates.append(f"{key} = ?")
            params.append(val)
    if not updates:
        return get_paper_project(paper_id)
    updates.append("updated_at = ?")
    params.append(_now())
    params.append(paper_id)
    with get_conn() as conn:
        conn.execute(f"UPDATE paper_projects SET {', '.join(updates)} WHERE id = ?", params)
    return get_paper_project(paper_id)


def delete_paper_project(paper_id: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM paper_projects WHERE id = ?", (paper_id,))
        return cur.rowcount > 0


def list_paper_figures(paper_id: str) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM paper_figures WHERE paper_id = ? ORDER BY order_index ASC, created_at ASC",
            (paper_id,),
        ).fetchall()
        return [_figure_dict(r) for r in rows]


def get_paper_figure(figure_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM paper_figures WHERE id = ?", (figure_id,)).fetchone()
        return _figure_dict(row) if row else None


def create_paper_figure(
    *,
    paper_id: str,
    label: str,
    title: str,
    file_path: str,
    preview_path: str = "",
    file_kind: str = "png",
    width_px: int = 0,
    height_px: int = 0,
    dpi: int = 0,
    layout_span: str = "single",
    width_spec: str = r"0.96\linewidth",
    subfigures: list[dict[str, Any]] | None = None,
    caption: str = "",
    key_findings: list[str] | None = None,
    data_file_path: str = "",
    data_summary: dict[str, Any] | None = None,
    vision_analysis: dict[str, Any] | None = None,
) -> dict[str, Any]:
    fid = "fig_" + uuid.uuid4().hex[:10]
    now = _now()
    with get_conn() as conn:
        max_ord = conn.execute(
            "SELECT COALESCE(MAX(order_index), 0) FROM paper_figures WHERE paper_id = ?",
            (paper_id,),
        ).fetchone()[0]
        order_index = int(max_ord) + 1
        conn.execute(
            """
            INSERT INTO paper_figures
            (id, paper_id, order_index, label, title, file_path, preview_path, file_kind,
             width_px, height_px, dpi, layout_span, width_spec, subfigures_json, caption,
             key_findings_json, data_file_path, data_summary_json, vision_analysis_json,
             created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                fid,
                paper_id,
                order_index,
                label,
                title,
                file_path,
                preview_path,
                file_kind,
                int(width_px),
                int(height_px),
                int(dpi),
                layout_span if layout_span in {"single", "double"} else "single",
                width_spec or r"0.96\linewidth",
                json.dumps(subfigures or [], ensure_ascii=False),
                caption,
                json.dumps(key_findings or [], ensure_ascii=False),
                data_file_path,
                json.dumps(data_summary or {}, ensure_ascii=False),
                json.dumps(vision_analysis or {}, ensure_ascii=False),
                now,
                now,
            ),
        )
        conn.execute("UPDATE paper_projects SET updated_at = ? WHERE id = ?", (now, paper_id))
        row = conn.execute("SELECT * FROM paper_figures WHERE id = ?", (fid,)).fetchone()
        return _figure_dict(row)


def update_paper_figure(figure_id: str, **fields: Any) -> dict[str, Any] | None:
    allowed = {
        "order_index",
        "label",
        "title",
        "layout_span",
        "width_spec",
        "subfigures",
        "caption",
        "key_findings",
        "data_file_path",
        "data_summary",
        "vision_analysis",
    }
    updates: list[str] = []
    params: list[Any] = []
    for key, val in fields.items():
        if key not in allowed:
            continue
        if key in {"subfigures", "key_findings", "data_summary", "vision_analysis"}:
            updates.append(f"{key}_json = ?")
            params.append(json.dumps(val if val is not None else ([] if key in {"subfigures", "key_findings"} else {}), ensure_ascii=False))
        else:
            updates.append(f"{key} = ?")
            params.append(val)
    if not updates:
        return get_paper_figure(figure_id)
    now = _now()
    updates.append("updated_at = ?")
    params.append(now)
    params.append(figure_id)
    with get_conn() as conn:
        conn.execute(f"UPDATE paper_figures SET {', '.join(updates)} WHERE id = ?", params)
        row = conn.execute("SELECT * FROM paper_figures WHERE id = ?", (figure_id,)).fetchone()
        if row:
            conn.execute("UPDATE paper_projects SET updated_at = ? WHERE id = ?", (now, row["paper_id"]))
            return _figure_dict(row)
        return None


def delete_paper_figure(figure_id: str) -> bool:
    with get_conn() as conn:
        row = conn.execute("SELECT paper_id FROM paper_figures WHERE id = ?", (figure_id,)).fetchone()
        if not row:
            return False
        paper_id = row["paper_id"]
        conn.execute("DELETE FROM paper_figures WHERE id = ?", (figure_id,))
        remaining = conn.execute(
            "SELECT id FROM paper_figures WHERE paper_id = ? ORDER BY order_index ASC, created_at ASC",
            (paper_id,),
        ).fetchall()
        for idx, r in enumerate(remaining, 1):
            conn.execute("UPDATE paper_figures SET order_index = ? WHERE id = ?", (idx, r["id"]))
        conn.execute("UPDATE paper_projects SET updated_at = ? WHERE id = ?", (_now(), paper_id))
        return True


def reorder_paper_figures(paper_id: str, ordered_ids: list[str]) -> list[dict[str, Any]]:
    with get_conn() as conn:
        existing = [
            r["id"]
            for r in conn.execute(
                "SELECT id FROM paper_figures WHERE paper_id = ? ORDER BY order_index ASC, created_at ASC",
                (paper_id,),
            ).fetchall()
        ]
        seen: set[str] = set()
        final_order: list[str] = []
        for fid in ordered_ids:
            if fid in existing and fid not in seen:
                final_order.append(fid)
                seen.add(fid)
        for fid in existing:
            if fid not in seen:
                final_order.append(fid)
        now = _now()
        for idx, fid in enumerate(final_order, 1):
            conn.execute(
                "UPDATE paper_figures SET order_index = ?, updated_at = ? WHERE id = ?",
                (idx, now, fid),
            )
        conn.execute("UPDATE paper_projects SET updated_at = ? WHERE id = ?", (now, paper_id))
    return list_paper_figures(paper_id)


# ---- Round 4: Project Pipeline & Continuous Knowledge Metabolism ----

def _pipeline_dict(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    d["auto_inject_knowledge"] = bool(d.get("auto_inject_knowledge", 1))
    d["stage_overrides"] = json.loads(d.pop("stage_overrides_json", "{}") or "{}")
    d["checklist"] = json.loads(d.pop("checklist_json", "[]") or "[]")
    return d


def _migrate_knowledge_cards_schema(conn: sqlite3.Connection) -> None:
    """Re-entrant, non-destructive migration adding evidence review & provenance columns to knowledge_cards.

    Preserves original IDs, sources, summaries, evidence, and history while demoting known unreviewed
    automatic verified_finding rows from legacy DBs so they cannot pose as confirmed findings.
    """
    existing_cols = {
        str(r["name"])
        for r in conn.execute("PRAGMA table_info(knowledge_cards)").fetchall()
    }
    add_cols = [
        ("verification_source", "TEXT NOT NULL DEFAULT ''"),
        ("review_state", "TEXT NOT NULL DEFAULT ''"),
        ("reviewed_by", "TEXT NOT NULL DEFAULT ''"),
        ("reviewed_at", "REAL NOT NULL DEFAULT 0"),
        ("review_note", "TEXT NOT NULL DEFAULT ''"),
        ("review_history_json", "TEXT NOT NULL DEFAULT '[]'"),
        ("revision", "INTEGER NOT NULL DEFAULT 1"),
    ]
    for col, spec in add_cols:
        if col not in existing_cols:
            conn.execute(f"ALTER TABLE knowledge_cards ADD COLUMN {col} {spec}")

    legacy_rows = conn.execute(
        "SELECT * FROM knowledge_cards WHERE review_state = '' OR review_state IS NULL"
    ).fetchall()
    for row in legacy_rows:
        cid = row["id"]
        ctype = str(row["card_type"] or "verified_finding")
        status = str(row["status"] or "active")
        source_type = str(row["source_type"] or "")
        source_label = str(row["source_label"] or "")
        fp = str(row["fingerprint"] or "")
        created_at = float(row["created_at"] or 0)
        try:
            tags = json.loads(row["tags_json"] or "[]")
            if not isinstance(tags, list):
                tags = []
        except Exception:
            tags = []
        tag_set = {str(t) for t in tags}

        if ctype != "verified_finding":
            vsrc = str(row["verification_source"] or "").strip() or (
                "manual_create" if source_type == "manual" else source_type
            )
            conn.execute(
                "UPDATE knowledge_cards SET review_state = 'not_required', verification_source = ? WHERE id = ?",
                (vsrc, cid),
            )
            continue

        # Classify legacy verified_finding rows without overwriting ID, body, source, or timestamps
        is_manual = source_type == "manual"
        is_mission_blind = (
            (fp.startswith("mission_sprint_pass:") or "mission_passed" in tag_set)
            and ("llm_blind" in tag_set or "独立模型盲审" in source_label)
        )
        is_mission_manual = (
            (fp.startswith("mission_sprint_pass:") or "mission_passed" in tag_set)
            and ("manual_verdict" in tag_set or "人工裁定" in source_label)
        )

        if is_manual:
            conn.execute(
                """
                UPDATE knowledge_cards
                SET review_state = 'confirmed',
                    verification_source = 'manual_create',
                    reviewed_by = CASE WHEN reviewed_by = '' THEN 'researcher' ELSE reviewed_by END,
                    reviewed_at = CASE WHEN reviewed_at = 0 THEN ? ELSE reviewed_at END
                WHERE id = ?
                """,
                (created_at, cid),
            )
        elif is_mission_manual:
            conn.execute(
                """
                UPDATE knowledge_cards
                SET review_state = 'confirmed',
                    verification_source = 'mission_manual_verdict',
                    reviewed_by = CASE WHEN reviewed_by = '' THEN 'researcher' ELSE reviewed_by END,
                    reviewed_at = CASE WHEN reviewed_at = 0 THEN ? ELSE reviewed_at END
                WHERE id = ?
                """,
                (created_at, cid),
            )
        elif is_mission_blind:
            conn.execute(
                """
                UPDATE knowledge_cards
                SET review_state = 'confirmed',
                    verification_source = 'mission_llm_blind',
                    reviewed_by = CASE WHEN reviewed_by = '' THEN 'llm_blind' ELSE reviewed_by END,
                    reviewed_at = CASE WHEN reviewed_at = 0 THEN ? ELSE reviewed_at END
                WHERE id = ?
                """,
                (created_at, cid),
            )
        else:
            auto_map = {
                "conversation": "auto_tool",
                "brainstorm": "auto_brainstorm",
                "paper_figure": "auto_figure",
                "ai_metabolism": "auto_distill",
            }
            vsrc = auto_map.get(source_type, "legacy_auto_unreviewed")
            next_status = "candidate" if status == "active" else status
            next_review_state = "rejected" if status == "rejected" else "pending"
            conn.execute(
                """
                UPDATE knowledge_cards
                SET status = ?,
                    review_state = ?,
                    verification_source = ?
                WHERE id = ?
                """,
                (next_status, next_review_state, vsrc, cid),
            )


def _migrate_missions_schema(conn: sqlite3.Connection) -> None:
    """Idempotent, backward-compatible migration for Batch B sprint execution records & contract binding."""
    now = _now()
    sprint_cols = {r["name"] for r in conn.execute("PRAGMA table_info(mission_sprints)").fetchall()}
    for col, ddl in (
        ("latest_attempt_id", "TEXT NOT NULL DEFAULT ''"),
        ("passed_attempt_id", "TEXT NOT NULL DEFAULT ''"),
        ("passed_evaluation_id", "TEXT NOT NULL DEFAULT ''"),
        ("passed_contract_hash", "TEXT NOT NULL DEFAULT ''"),
    ):
        if col not in sprint_cols:
            conn.execute(f"ALTER TABLE mission_sprints ADD COLUMN {col} {ddl}")

    ctr_cols = {r["name"] for r in conn.execute("PRAGMA table_info(sprint_contracts)").fetchall()}
    for col, ddl in (
        ("revision", "INTEGER NOT NULL DEFAULT 1"),
        ("contract_hash", "TEXT NOT NULL DEFAULT ''"),
    ):
        if col not in ctr_cols:
            conn.execute(f"ALTER TABLE sprint_contracts ADD COLUMN {col} {ddl}")

    ev_cols = {r["name"] for r in conn.execute("PRAGMA table_info(sprint_evaluations)").fetchall()}
    for col, ddl in (
        ("attempt_id", "TEXT NOT NULL DEFAULT ''"),
        ("contract_version", "INTEGER NOT NULL DEFAULT 1"),
        ("contract_revision", "INTEGER NOT NULL DEFAULT 1"),
        ("contract_hash", "TEXT NOT NULL DEFAULT ''"),
        ("contract_snapshot_json", "TEXT NOT NULL DEFAULT '{}'"),
        ("run_id", "TEXT NOT NULL DEFAULT ''"),
        ("assistant_message_id", "TEXT NOT NULL DEFAULT ''"),
        ("artifacts_json", "TEXT NOT NULL DEFAULT '[]'"),
    ):
        if col not in ev_cols:
            conn.execute(f"ALTER TABLE sprint_evaluations ADD COLUMN {col} {ddl}")

    # Backfill contract_hash idempotently for legacy sprint_contracts rows
    rows = conn.execute(
        "SELECT id, version, criteria_json FROM sprint_contracts WHERE contract_hash = ''"
    ).fetchall()
    for r in rows:
        try:
            criteria = json.loads(r["criteria_json"] or "[]")
        except Exception:
            criteria = []
        chash = compute_contract_hash(r["id"], int(r["version"] or 1), criteria)
        conn.execute(
            "UPDATE sprint_contracts SET contract_hash = ?, revision = CASE WHEN revision < 1 THEN 1 ELSE revision END WHERE id = ?",
            (chash, r["id"]),
        )

    # Process-restart recovery: any in-flight sprint attempt becomes interrupted & retryable (never auto-passed)
    conn.execute(
        """
        UPDATE sprint_attempts
        SET status = 'interrupted',
            error_detail = CASE
                WHEN error_detail = '' THEN '服务重启导致本次执行中断，未产生完整终态，可重新发起尝试。'
                ELSE error_detail
            END,
            finished_at = CASE WHEN finished_at = 0 THEN ? ELSE finished_at END,
            updated_at = ?
        WHERE status IN ('launching', 'running')
        """,
        (now, now),
    )
    conn.execute(
        "UPDATE mission_sprints SET status = 'failed', updated_at = ? WHERE status = 'running'",
        (now,),
    )


def _migrate_boards_schema(conn: sqlite3.Connection) -> None:
    """Idempotent, non-destructive migration for Batch C plan-board linkage, run binding, and leases."""
    now = _now()
    board_cols = {r["name"] for r in conn.execute("PRAGMA table_info(research_boards)").fetchall()}
    for col, ddl in (
        ("source_plan_id", "TEXT NOT NULL DEFAULT ''"),
        ("source_plan_version", "INTEGER NOT NULL DEFAULT 0"),
    ):
        if col not in board_cols:
            conn.execute(f"ALTER TABLE research_boards ADD COLUMN {col} {ddl}")

    card_cols = {r["name"] for r in conn.execute("PRAGMA table_info(board_cards)").fetchall()}
    for col, ddl in (
        ("source_kind", "TEXT NOT NULL DEFAULT 'manual'"),
        ("plan_id", "TEXT NOT NULL DEFAULT ''"),
        ("plan_block_id", "TEXT NOT NULL DEFAULT ''"),
        ("plan_version", "INTEGER NOT NULL DEFAULT 0"),
        ("depends_on_json", "TEXT NOT NULL DEFAULT '[]'"),
        ("requires_review", "INTEGER NOT NULL DEFAULT 0"),
        ("active_run_id", "TEXT NOT NULL DEFAULT ''"),
        ("active_assistant_message_id", "TEXT NOT NULL DEFAULT ''"),
        ("completed_message_id", "TEXT NOT NULL DEFAULT ''"),
        ("pre_run_status", "TEXT NOT NULL DEFAULT ''"),
        ("last_run_status", "TEXT NOT NULL DEFAULT ''"),
        ("last_run_error", "TEXT NOT NULL DEFAULT ''"),
        ("review_notes", "TEXT NOT NULL DEFAULT ''"),
        ("revision", "INTEGER NOT NULL DEFAULT 1"),
    ):
        if col not in card_cols:
            conn.execute(f"ALTER TABLE board_cards ADD COLUMN {col} {ddl}")

    # Idempotently classify legacy gathered-thread cards without touching manual cards
    conn.execute(
        """
        UPDATE board_cards
        SET source_kind = 'gathered_thread'
        WHERE source_kind = 'manual'
          AND plan_id = ''
          AND conversation_id != ''
          AND brief LIKE '从会话收拢%'
        """
    )

    # Clear stale single-server dispatch leases on process startup/restart
    conn.execute("DELETE FROM project_dispatch_leases")

    # Recover interrupted independent board cards on clean restart without guessing output
    conn.execute(
        """
        UPDATE board_cards
        SET column_status = CASE WHEN pre_run_status IN ('todo', 'review') THEN pre_run_status ELSE 'todo' END,
            last_run_status = 'interrupted',
            last_run_error = CASE
                WHEN last_run_error = '' THEN '服务重启导致本次执行中断，未落盘完整终态，请检查原会话或手动重试。'
                ELSE last_run_error
            END,
            active_run_id = '',
            active_assistant_message_id = '',
            updated_at = ?
        WHERE source_kind != 'plan_block'
          AND (last_run_status IN ('launching', 'running') OR column_status = 'doing')
        """,
        (now,),
    )


def _knowledge_dict(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    d["pinned"] = bool(d.get("pinned", 0))
    d["tags"] = json.loads(d.pop("tags_json", "[]") or "[]")
    d["metrics"] = json.loads(d.pop("metrics_json", "[]") or "[]")
    d["review_history"] = json.loads(d.pop("review_history_json", "[]") or "[]")
    d["verification_source"] = str(d.get("verification_source") or "")
    d["review_state"] = str(d.get("review_state") or ("not_required" if d.get("card_type") != "verified_finding" else "pending"))
    d["reviewed_by"] = str(d.get("reviewed_by") or "")
    d["reviewed_at"] = float(d.get("reviewed_at") or 0.0)
    d["review_note"] = str(d.get("review_note") or "")
    d["revision"] = max(1, int(d.get("revision") or 1))
    return d


def get_project_pipeline_record(project_id: str) -> dict[str, Any]:
    pid = project_id if project_id and project_id != "all" else "default"
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM project_pipelines WHERE project_id = ?", (pid,)).fetchone()
        if row:
            return _pipeline_dict(row)
        now = _now()
        proj = conn.execute("SELECT id, description FROM projects WHERE id = ?", (pid,)).fetchone()
        if not proj:
            pid = "default"
            row2 = conn.execute("SELECT * FROM project_pipelines WHERE project_id = ?", (pid,)).fetchone()
            if row2:
                return _pipeline_dict(row2)
        goal = (proj["description"] if proj else "") or ""
        conn.execute(
            """
            INSERT OR IGNORE INTO project_pipelines
            (project_id, goal, target_venue_id, auto_inject_knowledge, stage_overrides_json, checklist_json, last_metabolized_at, updated_at)
            VALUES (?, ?, '', 1, '{}', '[]', 0, ?)
            """,
            (pid, goal, now),
        )
        created = conn.execute("SELECT * FROM project_pipelines WHERE project_id = ?", (pid,)).fetchone()
        return _pipeline_dict(created)


def update_project_pipeline_record(project_id: str, **fields: Any) -> dict[str, Any]:
    rec = get_project_pipeline_record(project_id)
    pid = rec["project_id"]
    allowed = {"goal", "target_venue_id", "auto_inject_knowledge", "stage_overrides", "checklist", "last_metabolized_at"}
    updates: list[str] = []
    params: list[Any] = []
    for k, v in fields.items():
        if k not in allowed:
            continue
        if k == "stage_overrides":
            merged_ov = dict(rec.get("stage_overrides") or {})
            if isinstance(v, dict):
                for sid, entry in v.items():
                    if not isinstance(entry, dict):
                        continue
                    st_val = str(entry.get("status") or "").strip()
                    note_val = str(entry.get("note") or "").strip()
                    if st_val and st_val not in {"not_started", "in_progress", "completed", "blocked"}:
                        st_val = ""
                    if not st_val and not note_val:
                        merged_ov.pop(str(sid), None)
                    else:
                        merged_ov[str(sid)] = {"status": st_val, "note": note_val[:300]}
            updates.append("stage_overrides_json = ?")
            params.append(json.dumps(merged_ov, ensure_ascii=False))
        elif k == "checklist":
            # Merge by item id so toggling one item never freezes unrelated auto-verified items!
            by_id: dict[str, dict[str, Any]] = {
                str(it["id"]): dict(it)
                for it in (rec.get("checklist") or [])
                if isinstance(it, dict) and it.get("id")
            }
            if isinstance(v, list):
                for it in v:
                    if not isinstance(it, dict) or not it.get("id"):
                        continue
                    cid = str(it["id"])
                    if it.get("reset") is True:
                        by_id.pop(cid, None)
                        continue
                    prev = by_id.get(cid) or {"id": cid}
                    if "checked" in it and it["checked"] is not None:
                        prev["checked"] = bool(it["checked"])
                    if "note" in it and it["note"] is not None:
                        prev["note"] = str(it["note"])[:300]
                    by_id[cid] = prev
            updates.append("checklist_json = ?")
            params.append(json.dumps(list(by_id.values()), ensure_ascii=False))
        elif k == "auto_inject_knowledge":
            updates.append("auto_inject_knowledge = ?")
            params.append(1 if v else 0)
        else:
            updates.append(f"{k} = ?")
            params.append(v)
    if not updates:
        return rec
    updates.append("updated_at = ?")
    params.append(_now())
    params.append(pid)
    with get_conn() as conn:
        conn.execute(f"UPDATE project_pipelines SET {', '.join(updates)} WHERE project_id = ?", params)
        row = conn.execute("SELECT * FROM project_pipelines WHERE project_id = ?", (pid,)).fetchone()
        return _pipeline_dict(row)


def list_knowledge_cards(
    project_id: str = "default",
    *,
    card_type: str | None = None,
    status: str | None = None,
    query: str = "",
    limit: int = 200,
) -> list[dict[str, Any]]:
    pid = project_id if project_id and project_id != "all" else None
    clauses: list[str] = []
    params: list[Any] = []
    if pid:
        clauses.append("project_id = ?")
        params.append(pid)
    if card_type and card_type != "all":
        clauses.append("card_type = ?")
        params.append(card_type)
    if status and status != "all":
        clauses.append("status = ?")
        params.append(status)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    params.append(max(1, min(500, int(limit))))
    with get_conn() as conn:
        rows = conn.execute(
            f"SELECT * FROM knowledge_cards {where} ORDER BY pinned DESC, confidence DESC, updated_at DESC LIMIT ?",
            params,
        ).fetchall()
    items = [_knowledge_dict(r) for r in rows]
    q = (query or "").strip().lower()
    if q:
        items = [
            it
            for it in items
            if q in f"{it['title']} {it['summary']} {it['evidence']} {it['avoid_rule']} {it['doi_or_ref']} {' '.join(it['tags'])}".lower()
        ]
    return items


def get_knowledge_card(card_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM knowledge_cards WHERE id = ?", (card_id,)).fetchone()
        return _knowledge_dict(row) if row else None


def upsert_knowledge_card(
    *,
    project_id: str,
    card_type: str,
    title: str,
    summary: str = "",
    evidence: str = "",
    avoid_rule: str = "",
    doi_or_ref: str = "",
    source_type: str = "manual",
    source_id: str = "",
    source_label: str = "",
    confidence: float = 0.8,
    status: str = "active",
    pinned: bool = False,
    tags: list[str] | None = None,
    metrics: list[float] | None = None,
    fingerprint: str = "",
    verification_source: str = "",
    review_state: str = "",
    reviewed_by: str = "",
    reviewed_at: float = 0.0,
    review_note: str = "",
    review_history: list[dict[str, Any]] | None = None,
) -> tuple[dict[str, Any], bool]:
    """Insert a knowledge card or safely deduplicate by fingerprint without resurrecting rejected
    cards or overwriting human verdicts/evidence. Returns (card, created)."""
    pid = project_id if project_id and project_id != "all" else "default"
    ctype = card_type if card_type in {"verified_finding", "literature_evidence", "failure_lesson", "method_decision"} else "verified_finding"
    st = status if status in {"active", "candidate", "rejected", "superseded", "deprecated"} else "active"
    conf = max(0.05, min(1.0, float(confidence)))
    now = _now()

    resolved_vsrc = (verification_source or "").strip()
    if not resolved_vsrc:
        resolved_vsrc = "manual_create" if source_type == "manual" else source_type

    resolved_rstate = (review_state or "").strip()
    if not resolved_rstate:
        if ctype != "verified_finding":
            resolved_rstate = "not_required"
        elif st == "candidate":
            resolved_rstate = "pending"
        elif st == "rejected":
            resolved_rstate = "rejected"
        else:
            resolved_rstate = "confirmed"

    resolved_reviewed_by = (reviewed_by or "").strip()
    resolved_reviewed_at = float(reviewed_at or 0.0)
    if resolved_rstate == "confirmed" and not resolved_reviewed_by:
        resolved_reviewed_by = "researcher" if source_type == "manual" else resolved_vsrc
    if resolved_rstate == "confirmed" and resolved_reviewed_at <= 0:
        resolved_reviewed_at = now

    is_auto_recollection = resolved_vsrc.startswith("auto_") or st == "candidate"
    is_mission_pass = resolved_vsrc in {"mission_llm_blind", "mission_manual_verdict"}

    with get_conn() as conn:
        if fingerprint:
            existing = conn.execute(
                "SELECT * FROM knowledge_cards WHERE project_id = ? AND fingerprint = ?",
                (pid, fingerprint),
            ).fetchone()
            if existing:
                cur = _knowledge_dict(existing)
                # Never resurrect rejected or archived cards on re-collection
                if cur["status"] in {"rejected", "superseded", "deprecated"} or cur["review_state"] == "rejected":
                    return cur, False
                # Never let automatic re-collection overwrite human decisions, manual cards, or confirmed findings
                if is_auto_recollection and (
                    cur["source_type"] == "manual"
                    or cur["review_state"] == "confirmed"
                    or cur["verification_source"] in {"manual_create", "manual_review", "mission_llm_blind", "mission_manual_verdict"}
                    or bool(cur.get("reviewed_by"))
                    or bool(cur.get("review_history"))
                ):
                    return cur, False
                # Mission re-pass refreshes only if researcher did not manually review/override the card
                if is_mission_pass and cur["verification_source"] != "manual_review":
                    conn.execute(
                        """
                        UPDATE knowledge_cards
                        SET title = ?, summary = ?, evidence = ?, source_label = ?,
                            confidence = ?, verification_source = ?, reviewed_by = ?,
                            reviewed_at = ?, review_note = ?, updated_at = ?
                        WHERE id = ?
                        """,
                        (
                            title.strip()[:220],
                            summary.strip()[:1600],
                            evidence.strip()[:1600],
                            source_label[:160],
                            max(float(cur["confidence"]), conf),
                            resolved_vsrc,
                            resolved_reviewed_by,
                            resolved_reviewed_at,
                            (review_note or "").strip()[:600],
                            now,
                            cur["id"],
                        ),
                    )
                    refreshed = conn.execute("SELECT * FROM knowledge_cards WHERE id = ?", (cur["id"],)).fetchone()
                    return _knowledge_dict(refreshed), False

                # Safe idempotent refresh for still-unreviewed candidate or non-finding auto card
                merged_conf = max(float(cur["confidence"]), conf)
                merged_metrics = list(cur.get("metrics") or [])
                if metrics and cur.get("source_type") != "manual":
                    for mv in metrics:
                        if mv not in merged_metrics and len(merged_metrics) < 30:
                            merged_metrics.append(mv)
                if merged_conf != float(cur["confidence"]) or merged_metrics != list(cur.get("metrics") or []):
                    conn.execute(
                        "UPDATE knowledge_cards SET confidence = ?, metrics_json = ?, updated_at = ? WHERE id = ?",
                        (merged_conf, json.dumps(merged_metrics, ensure_ascii=False), now, cur["id"]),
                    )
                    refreshed = conn.execute("SELECT * FROM knowledge_cards WHERE id = ?", (cur["id"],)).fetchone()
                    return _knowledge_dict(refreshed), False
                return cur, False

        cid = "kc_" + uuid.uuid4().hex[:10]
        conn.execute(
            """
            INSERT INTO knowledge_cards
            (id, project_id, card_type, title, summary, evidence, avoid_rule, doi_or_ref,
             source_type, source_id, source_label, confidence, status, pinned,
             tags_json, metrics_json, fingerprint, superseded_by,
             verification_source, review_state, reviewed_by, reviewed_at, review_note, review_history_json, revision,
             created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?, ?, ?, 1, ?, ?)
            """,
            (
                cid,
                pid,
                ctype,
                title.strip()[:220],
                summary.strip()[:1600],
                evidence.strip()[:1600],
                avoid_rule.strip()[:600],
                doi_or_ref.strip()[:240],
                source_type,
                source_id,
                source_label[:160],
                conf,
                st,
                1 if (pinned and st == "active") else 0,
                json.dumps(tags or [], ensure_ascii=False),
                json.dumps(metrics or [], ensure_ascii=False),
                fingerprint,
                resolved_vsrc,
                resolved_rstate,
                resolved_reviewed_by,
                resolved_reviewed_at,
                (review_note or "").strip()[:600],
                json.dumps(review_history or [], ensure_ascii=False),
                now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM knowledge_cards WHERE id = ?", (cid,)).fetchone()
        return _knowledge_dict(row), True


def update_knowledge_card(card_id: str, *, expected_revision: int | None = None, **fields: Any) -> dict[str, Any] | None:
    allowed = {
        "card_type",
        "title",
        "summary",
        "evidence",
        "avoid_rule",
        "doi_or_ref",
        "confidence",
        "status",
        "pinned",
        "tags",
        "metrics",
        "superseded_by",
    }
    valid_types = {"verified_finding", "literature_evidence", "failure_lesson", "method_decision"}
    valid_statuses = {"active", "candidate", "rejected", "superseded", "deprecated"}
    limits = {"title": 220, "summary": 1600, "evidence": 1600, "avoid_rule": 600, "doi_or_ref": 240}
    updates: list[str] = []
    params: list[Any] = []
    for k, v in fields.items():
        if k not in allowed:
            continue
        if k == "card_type":
            if str(v) not in valid_types:
                continue
            updates.append("card_type = ?")
            params.append(str(v))
        elif k == "status":
            if str(v) not in valid_statuses:
                continue
            updates.append("status = ?")
            params.append(str(v))
        elif k in {"tags", "metrics"}:
            updates.append(f"{k}_json = ?")
            params.append(json.dumps(v or [], ensure_ascii=False))
        elif k == "pinned":
            updates.append("pinned = ?")
            params.append(1 if v else 0)
        elif k == "confidence":
            updates.append("confidence = ?")
            params.append(max(0.05, min(1.0, float(v))))
        elif k in limits:
            updates.append(f"{k} = ?")
            params.append(str(v or "").strip()[: limits[k]])
        else:
            updates.append(f"{k} = ?")
            params.append(v)
    if not updates:
        return get_knowledge_card(card_id)
    updates.append("revision = revision + 1")
    updates.append("updated_at = ?")
    params.append(_now())
    with get_conn() as conn:
        if expected_revision is not None:
            params.extend([card_id, int(expected_revision)])
            cur = conn.execute(
                f"UPDATE knowledge_cards SET {', '.join(updates)} WHERE id = ? AND revision = ?",
                params,
            )
            if cur.rowcount == 0:
                return None
        else:
            params.append(card_id)
            conn.execute(f"UPDATE knowledge_cards SET {', '.join(updates)} WHERE id = ?", params)
        row = conn.execute("SELECT * FROM knowledge_cards WHERE id = ?", (card_id,)).fetchone()
        return _knowledge_dict(row) if row else None


def apply_knowledge_card_review(
    card_id: str,
    *,
    expected_revision: int,
    next_status: str,
    next_review_state: str,
    verification_source: str,
    reviewed_by: str,
    review_note: str,
    history_entry: dict[str, Any],
    pinned: bool | None = None,
) -> dict[str, Any] | None:
    """Atomically apply a dedicated review decision using optimistic revision locking."""
    now = _now()
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM knowledge_cards WHERE id = ?", (card_id,)).fetchone()
        if not row or int(row["revision"] or 1) != int(expected_revision):
            return None
        history = json.loads(row["review_history_json"] or "[]")
        if not isinstance(history, list):
            history = []
        history.append({**history_entry, "ts": now})
        next_pinned = int(row["pinned"] or 0) if pinned is None else (1 if pinned else 0)
        cur = conn.execute(
            """
            UPDATE knowledge_cards
            SET status = ?,
                review_state = ?,
                verification_source = ?,
                reviewed_by = ?,
                reviewed_at = ?,
                review_note = ?,
                review_history_json = ?,
                pinned = ?,
                revision = revision + 1,
                updated_at = ?
            WHERE id = ? AND revision = ?
            """,
            (
                next_status,
                next_review_state,
                verification_source,
                reviewed_by[:120],
                now,
                review_note[:600],
                json.dumps(history[-40:], ensure_ascii=False),
                next_pinned,
                now,
                card_id,
                int(expected_revision),
            ),
        )
        if cur.rowcount == 0:
            return None
        updated = conn.execute("SELECT * FROM knowledge_cards WHERE id = ?", (card_id,)).fetchone()
        return _knowledge_dict(updated) if updated else None


def delete_knowledge_card(card_id: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM knowledge_cards WHERE id = ?", (card_id,))
        return cur.rowcount > 0


# ---- Round 5B: Research Boards (Alma-style Multi-Agent Kanban) ----

def _board_card_dict(row: sqlite3.Row) -> dict[str, Any]:
    keys = row.keys()
    return {
        "id": row["id"],
        "board_id": row["board_id"],
        "title": row["title"],
        "brief": row["brief"],
        "column_status": row["column_status"],
        "runtime_kind": row["runtime_kind"],
        "engine_id": row["engine_id"],
        "model": row["model"],
        "effort": row["effort"],
        "isolated": bool(row["isolated"]),
        "conversation_id": row["conversation_id"],
        "last_summary": row["last_summary"],
        "order_index": int(row["order_index"]),
        "source_kind": (row["source_kind"] or "manual") if "source_kind" in keys else "manual",
        "plan_id": (row["plan_id"] or "") if "plan_id" in keys else "",
        "plan_block_id": (row["plan_block_id"] or "") if "plan_block_id" in keys else "",
        "plan_version": int(row["plan_version"] or 0) if "plan_version" in keys else 0,
        "depends_on": json.loads((row["depends_on_json"] or "[]") if "depends_on_json" in keys else "[]"),
        "requires_review": bool(row["requires_review"]) if "requires_review" in keys else False,
        "active_run_id": (row["active_run_id"] or "") if "active_run_id" in keys else "",
        "active_assistant_message_id": (row["active_assistant_message_id"] or "") if "active_assistant_message_id" in keys else "",
        "completed_message_id": (row["completed_message_id"] or "") if "completed_message_id" in keys else "",
        "pre_run_status": (row["pre_run_status"] or "") if "pre_run_status" in keys else "",
        "last_run_status": (row["last_run_status"] or "") if "last_run_status" in keys else "",
        "last_run_error": (row["last_run_error"] or "") if "last_run_error" in keys else "",
        "review_notes": (row["review_notes"] or "") if "review_notes" in keys else "",
        "revision": int(row["revision"] or 1) if "revision" in keys else 1,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _board_dict(row: sqlite3.Row, cards: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    keys = row.keys()
    data: dict[str, Any] = {
        "id": row["id"],
        "project_id": row["project_id"],
        "title": row["title"],
        "description": row["description"],
        "auto_run": bool(row["auto_run"]),
        "max_parallel": int(row["max_parallel"]),
        "default_runtime_kind": row["default_runtime_kind"],
        "default_engine_id": row["default_engine_id"],
        "source_plan_id": (row["source_plan_id"] or "") if "source_plan_id" in keys else "",
        "source_plan_version": int(row["source_plan_version"] or 0) if "source_plan_version" in keys else 0,
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    if cards is not None:
        data["cards"] = cards
    return data


def list_boards(project_id: str | None = None) -> list[dict[str, Any]]:
    with get_conn() as conn:
        if project_id and project_id != "all":
            rows = conn.execute(
                "SELECT * FROM research_boards WHERE project_id = ? ORDER BY updated_at DESC",
                (project_id,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM research_boards ORDER BY updated_at DESC").fetchall()
        boards: list[dict[str, Any]] = []
        for r in rows:
            c_rows = conn.execute(
                "SELECT * FROM board_cards WHERE board_id = ? ORDER BY order_index ASC, created_at ASC",
                (r["id"],),
            ).fetchall()
            cards = [_board_card_dict(cr) for cr in c_rows]
            boards.append(_board_dict(r, cards))
        return boards


def create_board(
    *,
    project_id: str = "default",
    title: str = "科研任务看板",
    description: str = "",
    auto_run: bool = False,
    max_parallel: int = 2,
    default_runtime_kind: str = "native",
    default_engine_id: str = "primary",
    source_plan_id: str = "",
    source_plan_version: int = 0,
) -> dict[str, Any]:
    bid = "brd_" + uuid.uuid4().hex[:10]
    pid = project_id if project_id and project_id != "all" else "default"
    now = _now()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO research_boards
            (id, project_id, title, description, auto_run, max_parallel,
             default_runtime_kind, default_engine_id, source_plan_id, source_plan_version, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                bid,
                pid,
                (title or "科研任务看板").strip()[:120],
                (description or "").strip()[:600],
                1 if auto_run else 0,
                max(1, min(8, int(max_parallel))),
                "cli" if default_runtime_kind == "cli" else "native",
                (default_engine_id or "primary").strip()[:80],
                (source_plan_id or "").strip()[:80],
                max(0, int(source_plan_version or 0)),
                now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM research_boards WHERE id = ?", (bid,)).fetchone()
        return _board_dict(row, [])


def find_board_by_plan(project_id: str, plan_id: str) -> dict[str, Any] | None:
    if not plan_id:
        return None
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM research_boards WHERE project_id = ? AND source_plan_id = ? ORDER BY created_at ASC LIMIT 1",
            (project_id, plan_id),
        ).fetchone()
        if not row:
            return None
        c_rows = conn.execute(
            "SELECT * FROM board_cards WHERE board_id = ? ORDER BY order_index ASC, created_at ASC",
            (row["id"],),
        ).fetchall()
        return _board_dict(row, [_board_card_dict(cr) for cr in c_rows])


def get_board(board_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM research_boards WHERE id = ?", (board_id,)).fetchone()
        if not row:
            return None
        c_rows = conn.execute(
            "SELECT * FROM board_cards WHERE board_id = ? ORDER BY order_index ASC, created_at ASC",
            (board_id,),
        ).fetchall()
        return _board_dict(row, [_board_card_dict(cr) for cr in c_rows])


def update_board(board_id: str, **fields: Any) -> dict[str, Any] | None:
    allowed = {
        "title",
        "description",
        "auto_run",
        "max_parallel",
        "default_runtime_kind",
        "default_engine_id",
        "source_plan_id",
        "source_plan_version",
    }
    updates: list[str] = []
    params: list[Any] = []
    for k, v in fields.items():
        if k not in allowed or v is None:
            continue
        if k == "auto_run":
            updates.append("auto_run = ?")
            params.append(1 if v else 0)
        elif k == "max_parallel":
            updates.append("max_parallel = ?")
            params.append(max(1, min(8, int(v))))
        elif k == "source_plan_version":
            updates.append("source_plan_version = ?")
            params.append(max(0, int(v)))
        elif k == "default_runtime_kind":
            updates.append("default_runtime_kind = ?")
            params.append("cli" if v == "cli" else "native")
        elif k == "title":
            updates.append("title = ?")
            params.append(str(v).strip()[:120] or "科研任务看板")
        elif k == "description":
            updates.append("description = ?")
            params.append(str(v).strip()[:600])
        else:
            updates.append(f"{k} = ?")
            params.append(str(v).strip()[:80])
    if not updates:
        return get_board(board_id)
    updates.append("updated_at = ?")
    params.append(_now())
    params.append(board_id)
    with get_conn() as conn:
        conn.execute(f"UPDATE research_boards SET {', '.join(updates)} WHERE id = ?", params)
    return get_board(board_id)


def delete_board(board_id: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM research_boards WHERE id = ?", (board_id,))
        return cur.rowcount > 0


def create_board_card(
    *,
    board_id: str,
    title: str,
    brief: str = "",
    column_status: str = "todo",
    runtime_kind: str = "native",
    engine_id: str = "primary",
    model: str = "",
    effort: str = "high",
    isolated: bool = False,
    conversation_id: str = "",
    last_summary: str = "",
    source_kind: str = "manual",
    plan_id: str = "",
    plan_block_id: str = "",
    plan_version: int = 0,
    depends_on: list[str] | None = None,
    requires_review: bool = False,
    active_run_id: str = "",
    active_assistant_message_id: str = "",
    completed_message_id: str = "",
    pre_run_status: str = "",
    last_run_status: str = "",
    last_run_error: str = "",
    review_notes: str = "",
) -> dict[str, Any]:
    cid = "crd_" + uuid.uuid4().hex[:10]
    col = column_status if column_status in {"todo", "doing", "review", "done"} else "todo"
    sk = source_kind if source_kind in {"manual", "gathered_thread", "plan_block"} else "manual"
    now = _now()
    with get_conn() as conn:
        mx = conn.execute(
            "SELECT COALESCE(MAX(order_index), -1) AS m FROM board_cards WHERE board_id = ? AND column_status = ?",
            (board_id, col),
        ).fetchone()
        next_order = int(mx["m"]) + 1 if mx else 0
        conn.execute(
            """
            INSERT INTO board_cards
            (id, board_id, title, brief, column_status, runtime_kind, engine_id, model, effort,
             isolated, conversation_id, last_summary, order_index,
             source_kind, plan_id, plan_block_id, plan_version, depends_on_json, requires_review,
             active_run_id, active_assistant_message_id, completed_message_id, pre_run_status,
             last_run_status, last_run_error, review_notes, revision, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 1, ?, ?)
            """,
            (
                cid,
                board_id,
                (title or "未命名科研卡片").strip()[:160],
                (brief or "").strip()[:3000],
                col,
                "cli" if runtime_kind == "cli" else "native",
                (engine_id or "primary").strip()[:80],
                (model or "").strip()[:120],
                effort if effort in {"low", "medium", "high", "max"} else "high",
                1 if isolated else 0,
                (conversation_id or "").strip(),
                (last_summary or "").strip()[:600],
                next_order,
                sk,
                (plan_id or "").strip()[:80],
                (plan_block_id or "").strip()[:80],
                max(0, int(plan_version or 0)),
                json.dumps([str(x).strip() for x in (depends_on or []) if str(x).strip()], ensure_ascii=False),
                1 if requires_review else 0,
                (active_run_id or "").strip()[:120],
                (active_assistant_message_id or "").strip()[:120],
                (completed_message_id or "").strip()[:120],
                (pre_run_status or "").strip()[:40],
                (last_run_status or "").strip()[:40],
                (last_run_error or "").strip()[:600],
                (review_notes or "").strip()[:1200],
                now,
                now,
            ),
        )
        conn.execute("UPDATE research_boards SET updated_at = ? WHERE id = ?", (now, board_id))
        row = conn.execute("SELECT * FROM board_cards WHERE id = ?", (cid,)).fetchone()
        return _board_card_dict(row)


def get_board_card(card_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM board_cards WHERE id = ?", (card_id,)).fetchone()
        return _board_card_dict(row) if row else None


def update_board_card(card_id: str, **fields: Any) -> dict[str, Any] | None:
    allowed = {
        "title",
        "brief",
        "column_status",
        "runtime_kind",
        "engine_id",
        "model",
        "effort",
        "isolated",
        "conversation_id",
        "last_summary",
        "order_index",
        "source_kind",
        "plan_id",
        "plan_block_id",
        "plan_version",
        "depends_on",
        "requires_review",
        "active_run_id",
        "active_assistant_message_id",
        "completed_message_id",
        "pre_run_status",
        "last_run_status",
        "last_run_error",
        "review_notes",
    }
    updates: list[str] = []
    params: list[Any] = []
    for k, v in fields.items():
        if k not in allowed or v is None:
            continue
        if k == "column_status":
            if str(v) not in {"todo", "doing", "review", "done"}:
                continue
            updates.append("column_status = ?")
            params.append(str(v))
        elif k == "source_kind":
            if str(v) not in {"manual", "gathered_thread", "plan_block"}:
                continue
            updates.append("source_kind = ?")
            params.append(str(v))
        elif k == "runtime_kind":
            updates.append("runtime_kind = ?")
            params.append("cli" if v == "cli" else "native")
        elif k in {"isolated", "requires_review"}:
            updates.append(f"{k} = ?")
            params.append(1 if v else 0)
        elif k in {"order_index", "plan_version"}:
            updates.append(f"{k} = ?")
            params.append(int(v))
        elif k == "depends_on":
            updates.append("depends_on_json = ?")
            params.append(json.dumps([str(x).strip() for x in (v or []) if str(x).strip()], ensure_ascii=False))
        elif k == "title":
            updates.append("title = ?")
            params.append(str(v).strip()[:160])
        elif k == "brief":
            updates.append("brief = ?")
            params.append(str(v).strip()[:3000])
        elif k in {"last_summary", "last_run_error"}:
            updates.append(f"{k} = ?")
            params.append(str(v).strip()[:600])
        elif k == "review_notes":
            updates.append("review_notes = ?")
            params.append(str(v).strip()[:1200])
        else:
            updates.append(f"{k} = ?")
            params.append(str(v).strip()[:120])
    if not updates:
        return get_board_card(card_id)
    now = _now()
    updates.append("revision = revision + 1")
    updates.append("updated_at = ?")
    params.append(now)
    params.append(card_id)
    with get_conn() as conn:
        conn.execute(f"UPDATE board_cards SET {', '.join(updates)} WHERE id = ?", params)
        row = conn.execute("SELECT * FROM board_cards WHERE id = ?", (card_id,)).fetchone()
        if row:
            conn.execute("UPDATE research_boards SET updated_at = ? WHERE id = ?", (now, row["board_id"]))
            return _board_card_dict(row)
        return None


def delete_board_card(card_id: str) -> bool:
    with get_conn() as conn:
        row = conn.execute("SELECT board_id FROM board_cards WHERE id = ?", (card_id,)).fetchone()
        cur = conn.execute("DELETE FROM board_cards WHERE id = ?", (card_id,))
        if row:
            conn.execute("UPDATE research_boards SET updated_at = ? WHERE id = ?", (_now(), row["board_id"]))
        return cur.rowcount > 0


# ---- Batch C: Single-Server Per-Project Dispatch Leases ----

def _lease_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "lease_key": row["lease_key"],
        "project_id": row["project_id"],
        "board_id": row["board_id"],
        "card_id": row["card_id"],
        "plan_id": row["plan_id"],
        "block_id": row["block_id"],
        "conversation_id": row["conversation_id"],
        "run_id": row["run_id"],
        "assistant_message_id": row["assistant_message_id"],
        "status": row["status"],
        "expires_at": float(row["expires_at"] or 0),
        "created_at": float(row["created_at"] or 0),
        "updated_at": float(row["updated_at"] or 0),
    }


def list_dispatch_leases(project_id: str | None = None) -> list[dict[str, Any]]:
    with get_conn() as conn:
        if project_id:
            rows = conn.execute(
                "SELECT * FROM project_dispatch_leases WHERE project_id = ? ORDER BY created_at ASC",
                (project_id,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM project_dispatch_leases ORDER BY created_at ASC").fetchall()
        return [_lease_dict(r) for r in rows]


def upsert_dispatch_lease(
    *,
    lease_key: str,
    project_id: str,
    board_id: str = "",
    card_id: str = "",
    plan_id: str = "",
    block_id: str = "",
    conversation_id: str = "",
    run_id: str = "",
    assistant_message_id: str = "",
    status: str = "reserved",
    expires_at: float = 0.0,
    now: float | None = None,
) -> dict[str, Any]:
    ts = float(now) if now is not None else _now()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO project_dispatch_leases
            (lease_key, project_id, board_id, card_id, plan_id, block_id,
             conversation_id, run_id, assistant_message_id, status, expires_at, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(lease_key) DO UPDATE SET
                project_id = excluded.project_id,
                board_id = CASE WHEN excluded.board_id != '' THEN excluded.board_id ELSE project_dispatch_leases.board_id END,
                card_id = CASE WHEN excluded.card_id != '' THEN excluded.card_id ELSE project_dispatch_leases.card_id END,
                plan_id = CASE WHEN excluded.plan_id != '' THEN excluded.plan_id ELSE project_dispatch_leases.plan_id END,
                block_id = CASE WHEN excluded.block_id != '' THEN excluded.block_id ELSE project_dispatch_leases.block_id END,
                conversation_id = excluded.conversation_id,
                run_id = excluded.run_id,
                assistant_message_id = excluded.assistant_message_id,
                status = excluded.status,
                expires_at = excluded.expires_at,
                updated_at = excluded.updated_at
            """,
            (
                lease_key,
                project_id,
                board_id,
                card_id,
                plan_id,
                block_id,
                conversation_id,
                run_id,
                assistant_message_id,
                status if status in {"reserved", "running"} else "reserved",
                float(expires_at or 0.0),
                ts,
                ts,
            ),
        )
        row = conn.execute("SELECT * FROM project_dispatch_leases WHERE lease_key = ?", (lease_key,)).fetchone()
        return _lease_dict(row)


def delete_dispatch_lease(lease_key: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM project_dispatch_leases WHERE lease_key = ?", (lease_key,))
        return cur.rowcount > 0


def delete_dispatch_leases(lease_keys: list[str]) -> int:
    if not lease_keys:
        return 0
    with get_conn() as conn:
        placeholders = ",".join("?" for _ in lease_keys)
        cur = conn.execute(f"DELETE FROM project_dispatch_leases WHERE lease_key IN ({placeholders})", list(lease_keys))
        return cur.rowcount


# ---- Round 5C: Scientific Missions (Sprint Contracts & Independent Evaluations) ----

def _contract_dict(row: sqlite3.Row) -> dict[str, Any]:
    keys = row.keys()
    criteria = json.loads(row["criteria_json"] or "[]")
    version = int(row["version"])
    revision = int(row["revision"]) if "revision" in keys and row["revision"] is not None else 1
    chash = str(row["contract_hash"] or "") if "contract_hash" in keys else ""
    if not chash:
        chash = compute_contract_hash(row["id"], version, criteria)
    return {
        "id": row["id"],
        "sprint_id": row["sprint_id"],
        "version": version,
        "revision": max(1, revision),
        "contract_hash": chash,
        "criteria": criteria,
        "negotiation_log": json.loads(row["negotiation_log_json"] or "[]"),
        "status": row["status"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _attempt_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "project_id": row["project_id"],
        "mission_id": row["mission_id"],
        "sprint_id": row["sprint_id"],
        "attempt_number": int(row["attempt_number"]),
        "contract_id": row["contract_id"],
        "contract_version": int(row["contract_version"] or 1),
        "contract_revision": int(row["contract_revision"] or 1),
        "contract_hash": row["contract_hash"] or "",
        "contract_snapshot": json.loads(row["contract_snapshot_json"] or "{}"),
        "conversation_id": row["conversation_id"] or "",
        "run_id": row["run_id"] or "",
        "user_message_id": row["user_message_id"] or "",
        "assistant_message_id": row["assistant_message_id"] or "",
        "status": row["status"],
        "error_detail": row["error_detail"] or "",
        "result_summary": row["result_summary"] or "",
        "artifacts": json.loads(row["artifacts_json"] or "[]"),
        "workspace_baseline": json.loads(row["workspace_baseline_json"] or "{}"),
        "extra_instruction": row["extra_instruction"] or "",
        "started_at": float(row["started_at"] or row["created_at"] or 0),
        "finished_at": float(row["finished_at"] or 0),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def _evaluation_dict(row: sqlite3.Row) -> dict[str, Any]:
    keys = row.keys()
    return {
        "id": row["id"],
        "sprint_id": row["sprint_id"],
        "contract_id": row["contract_id"],
        "attempt_number": int(row["attempt_number"]),
        "attempt_id": (row["attempt_id"] or "") if "attempt_id" in keys else "",
        "contract_version": int(row["contract_version"] or 1) if "contract_version" in keys else 1,
        "contract_revision": int(row["contract_revision"] or 1) if "contract_revision" in keys else 1,
        "contract_hash": (row["contract_hash"] or "") if "contract_hash" in keys else "",
        "contract_snapshot": json.loads((row["contract_snapshot_json"] or "{}") if "contract_snapshot_json" in keys else "{}"),
        "generator_conversation_id": row["generator_conversation_id"],
        "evaluator_conversation_id": row["evaluator_conversation_id"],
        "run_id": (row["run_id"] or "") if "run_id" in keys else "",
        "assistant_message_id": (row["assistant_message_id"] or "") if "assistant_message_id" in keys else "",
        "artifacts": json.loads((row["artifacts_json"] or "[]") if "artifacts_json" in keys else "[]"),
        "grades": json.loads(row["grades_json"] or "[]"),
        "overall_score": float(row["overall_score"]),
        "overall_passed": bool(row["overall_passed"]),
        "feedback_summary": row["feedback_summary"],
        "evaluator_mode": row["evaluator_mode"],
        "created_at": row["created_at"],
    }


def _sprint_dict(
    row: sqlite3.Row,
    contracts: list[dict[str, Any]] | None = None,
    evaluations: list[dict[str, Any]] | None = None,
    attempts: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    keys = row.keys()
    attempt_count = int(row["attempt_count"])
    d: dict[str, Any] = {
        "id": row["id"],
        "mission_id": row["mission_id"],
        "sprint_number": int(row["sprint_number"]),
        "title": row["title"],
        "description": row["description"],
        "status": row["status"],
        "generator_conversation_id": row["generator_conversation_id"],
        "evaluator_conversation_id": row["evaluator_conversation_id"],
        "attempt_count": attempt_count,
        "max_attempts": int(row["max_attempts"]),
        "latest_attempt_id": (row["latest_attempt_id"] or "") if "latest_attempt_id" in keys else "",
        "passed_attempt_id": (row["passed_attempt_id"] or "") if "passed_attempt_id" in keys else "",
        "passed_evaluation_id": (row["passed_evaluation_id"] or "") if "passed_evaluation_id" in keys else "",
        "passed_contract_hash": (row["passed_contract_hash"] or "") if "passed_contract_hash" in keys else "",
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    if contracts is not None:
        d["contracts"] = contracts
        d["active_contract"] = contracts[-1] if contracts else None
    if evaluations is not None:
        d["evaluations"] = evaluations
        d["latest_evaluation"] = evaluations[-1] if evaluations else None
    if attempts is not None:
        d["attempts"] = attempts
        d["latest_attempt"] = attempts[-1] if attempts else None
        d["legacy_unbound"] = bool(attempt_count > 0 and len(attempts) == 0)
    return d


def _mission_dict(row: sqlite3.Row, sprints: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    d: dict[str, Any] = {
        "id": row["id"],
        "project_id": row["project_id"],
        "title": row["title"],
        "objective": row["objective"],
        "status": row["status"],
        "generator_runtime_kind": row["generator_runtime_kind"],
        "generator_engine_id": row["generator_engine_id"],
        "evaluator_runtime_kind": row["evaluator_runtime_kind"],
        "evaluator_engine_id": row["evaluator_engine_id"],
        "shared_summary": row["shared_summary"],
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }
    if sprints is not None:
        d["sprints"] = sprints
        passed = sum(1 for s in sprints if s["status"] == "passed")
        d["progress"] = {
            "total": len(sprints),
            "passed": passed,
            "percent": int(round((passed / len(sprints)) * 100)) if sprints else 0,
        }
    return d


def _load_mission_sprints(conn: sqlite3.Connection, mission_id: str) -> list[dict[str, Any]]:
    s_rows = conn.execute(
        "SELECT * FROM mission_sprints WHERE mission_id = ? ORDER BY sprint_number ASC, created_at ASC",
        (mission_id,),
    ).fetchall()
    out: list[dict[str, Any]] = []
    for sr in s_rows:
        c_rows = conn.execute(
            "SELECT * FROM sprint_contracts WHERE sprint_id = ? ORDER BY version ASC, created_at ASC",
            (sr["id"],),
        ).fetchall()
        e_rows = conn.execute(
            "SELECT * FROM sprint_evaluations WHERE sprint_id = ? ORDER BY attempt_number ASC, created_at ASC",
            (sr["id"],),
        ).fetchall()
        a_rows = conn.execute(
            "SELECT * FROM sprint_attempts WHERE sprint_id = ? ORDER BY attempt_number ASC, created_at ASC",
            (sr["id"],),
        ).fetchall()
        out.append(
            _sprint_dict(
                sr,
                [_contract_dict(cr) for cr in c_rows],
                [_evaluation_dict(er) for er in e_rows],
                [_attempt_dict(ar) for ar in a_rows],
            )
        )
    return out


def list_missions(project_id: str | None = None) -> list[dict[str, Any]]:
    with get_conn() as conn:
        if project_id and project_id != "all":
            rows = conn.execute(
                "SELECT * FROM research_missions WHERE project_id = ? ORDER BY updated_at DESC",
                (project_id,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM research_missions ORDER BY updated_at DESC").fetchall()
        return [_mission_dict(r, _load_mission_sprints(conn, r["id"])) for r in rows]


def get_mission(mission_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM research_missions WHERE id = ?", (mission_id,)).fetchone()
        if not row:
            return None
        return _mission_dict(row, _load_mission_sprints(conn, mission_id))


def create_mission(
    *,
    project_id: str = "default",
    title: str,
    objective: str = "",
    generator_runtime_kind: str = "native",
    generator_engine_id: str = "primary",
    evaluator_runtime_kind: str = "native",
    evaluator_engine_id: str = "primary",
    shared_summary: str = "",
) -> dict[str, Any]:
    mid = "msn_" + uuid.uuid4().hex[:10]
    pid = project_id if project_id and project_id != "all" else "default"
    now = _now()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO research_missions
            (id, project_id, title, objective, status, generator_runtime_kind, generator_engine_id,
             evaluator_runtime_kind, evaluator_engine_id, shared_summary, created_at, updated_at)
            VALUES (?, ?, ?, ?, 'active', ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                mid,
                pid,
                (title or "科研长周期冲刺").strip()[:160],
                (objective or "").strip()[:3000],
                "cli" if generator_runtime_kind == "cli" else "native",
                (generator_engine_id or "primary").strip()[:80],
                "cli" if evaluator_runtime_kind == "cli" else "native",
                (evaluator_engine_id or "primary").strip()[:80],
                (shared_summary or "").strip()[:2000],
                now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM research_missions WHERE id = ?", (mid,)).fetchone()
        return _mission_dict(row, [])


def update_mission(mission_id: str, **fields: Any) -> dict[str, Any] | None:
    allowed = {
        "title",
        "objective",
        "status",
        "generator_runtime_kind",
        "generator_engine_id",
        "evaluator_runtime_kind",
        "evaluator_engine_id",
        "shared_summary",
    }
    updates: list[str] = []
    params: list[Any] = []
    for k, v in fields.items():
        if k not in allowed or v is None:
            continue
        if k == "status" and str(v) not in {"active", "completed", "paused"}:
            continue
        if k in {"generator_runtime_kind", "evaluator_runtime_kind"}:
            v = "cli" if v == "cli" else "native"
        updates.append(f"{k} = ?")
        params.append(str(v).strip()[:3000])
    if not updates:
        return get_mission(mission_id)
    updates.append("updated_at = ?")
    params.append(_now())
    params.append(mission_id)
    with get_conn() as conn:
        conn.execute(f"UPDATE research_missions SET {', '.join(updates)} WHERE id = ?", params)
    return get_mission(mission_id)


def delete_mission(mission_id: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM research_missions WHERE id = ?", (mission_id,))
        return cur.rowcount > 0


def create_mission_sprint(
    *,
    mission_id: str,
    title: str,
    description: str = "",
    max_attempts: int = 3,
    criteria: list[dict[str, Any]] | None = None,
    contract_status: str = "draft",
) -> dict[str, Any]:
    sid = "spr_" + uuid.uuid4().hex[:10]
    now = _now()
    with get_conn() as conn:
        mx = conn.execute(
            "SELECT COALESCE(MAX(sprint_number), 0) AS m FROM mission_sprints WHERE mission_id = ?",
            (mission_id,),
        ).fetchone()
        num = int(mx["m"]) + 1 if mx else 1
        st = "contract_draft" if criteria else "pending"
        conn.execute(
            """
            INSERT INTO mission_sprints
            (id, mission_id, sprint_number, title, description, status, generator_conversation_id,
             evaluator_conversation_id, attempt_count, max_attempts, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, '', '', 0, ?, ?, ?)
            """,
            (
                sid,
                mission_id,
                num,
                (title or f"Sprint {num}").strip()[:160],
                (description or "").strip()[:3000],
                st,
                max(1, min(10, int(max_attempts))),
                now,
                now,
            ),
        )
        contracts: list[dict[str, Any]] = []
        if criteria is not None:
            cid = "ctr_" + uuid.uuid4().hex[:10]
            cst = contract_status if contract_status in {"draft", "agreed", "revised"} else "draft"
            chash = compute_contract_hash(cid, 1, criteria)
            conn.execute(
                """
                INSERT INTO sprint_contracts
                (id, sprint_id, version, revision, contract_hash, criteria_json, negotiation_log_json, status, created_at, updated_at)
                VALUES (?, ?, 1, 1, ?, ?, ?, ?, ?, ?)
                """,
                (
                    cid,
                    sid,
                    chash,
                    json.dumps(criteria, ensure_ascii=False),
                    json.dumps([{"ts": now, "actor": "system", "note": "初始化冲刺验收契约 v1"}], ensure_ascii=False),
                    cst,
                    now,
                    now,
                ),
            )
            crow = conn.execute("SELECT * FROM sprint_contracts WHERE id = ?", (cid,)).fetchone()
            contracts.append(_contract_dict(crow))
        conn.execute("UPDATE research_missions SET updated_at = ? WHERE id = ?", (now, mission_id))
        row = conn.execute("SELECT * FROM mission_sprints WHERE id = ?", (sid,)).fetchone()
        return _sprint_dict(row, contracts, [], [])


def get_mission_sprint(sprint_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM mission_sprints WHERE id = ?", (sprint_id,)).fetchone()
        if not row:
            return None
        c_rows = conn.execute(
            "SELECT * FROM sprint_contracts WHERE sprint_id = ? ORDER BY version ASC, created_at ASC",
            (sprint_id,),
        ).fetchall()
        e_rows = conn.execute(
            "SELECT * FROM sprint_evaluations WHERE sprint_id = ? ORDER BY attempt_number ASC, created_at ASC",
            (sprint_id,),
        ).fetchall()
        a_rows = conn.execute(
            "SELECT * FROM sprint_attempts WHERE sprint_id = ? ORDER BY attempt_number ASC, created_at ASC",
            (sprint_id,),
        ).fetchall()
        return _sprint_dict(
            row,
            [_contract_dict(cr) for cr in c_rows],
            [_evaluation_dict(er) for er in e_rows],
            [_attempt_dict(ar) for ar in a_rows],
        )


def update_mission_sprint(sprint_id: str, **fields: Any) -> dict[str, Any] | None:
    allowed = {
        "title",
        "description",
        "status",
        "generator_conversation_id",
        "evaluator_conversation_id",
        "attempt_count",
        "max_attempts",
        "latest_attempt_id",
        "passed_attempt_id",
        "passed_evaluation_id",
        "passed_contract_hash",
    }
    valid_st = {"pending", "contract_draft", "running", "evaluating", "needs_rework", "failed", "passed"}
    updates: list[str] = []
    params: list[Any] = []
    for k, v in fields.items():
        if k not in allowed or v is None:
            continue
        if k == "status" and str(v) not in valid_st:
            continue
        if k in {"attempt_count", "max_attempts"}:
            updates.append(f"{k} = ?")
            params.append(int(v))
        else:
            updates.append(f"{k} = ?")
            params.append(str(v).strip()[:3000])
    if not updates:
        return get_mission_sprint(sprint_id)
    now = _now()
    updates.append("updated_at = ?")
    params.append(now)
    params.append(sprint_id)
    with get_conn() as conn:
        conn.execute(f"UPDATE mission_sprints SET {', '.join(updates)} WHERE id = ?", params)
        row = conn.execute("SELECT mission_id FROM mission_sprints WHERE id = ?", (sprint_id,)).fetchone()
        if row:
            conn.execute("UPDATE research_missions SET updated_at = ? WHERE id = ?", (now, row["mission_id"]))
    return get_mission_sprint(sprint_id)


def save_sprint_contract(
    *,
    sprint_id: str,
    criteria: list[dict[str, Any]],
    status: str = "agreed",
    note: str = "",
    bump_version: bool = False,
) -> dict[str, Any]:
    now = _now()
    st = status if status in {"draft", "agreed", "revised"} else "agreed"
    with get_conn() as conn:
        latest = conn.execute(
            "SELECT * FROM sprint_contracts WHERE sprint_id = ? ORDER BY version DESC LIMIT 1",
            (sprint_id,),
        ).fetchone()
        if latest and not bump_version:
            log = json.loads(latest["negotiation_log_json"] or "[]")
            if note.strip():
                log.append({"ts": now, "actor": "researcher", "note": note.strip()[:400]})
            elif st == "agreed":
                log.append({"ts": now, "actor": "researcher", "note": f"已签署验收契约 v{latest['version']}"})
            next_rev = int(latest["revision"] or 1) + 1
            chash = compute_contract_hash(latest["id"], int(latest["version"]), criteria)
            conn.execute(
                """
                UPDATE sprint_contracts
                SET revision = ?, contract_hash = ?, criteria_json = ?, negotiation_log_json = ?, status = ?, updated_at = ?
                WHERE id = ?
                """,
                (next_rev, chash, json.dumps(criteria, ensure_ascii=False), json.dumps(log[-30:], ensure_ascii=False), st, now, latest["id"]),
            )
            row = conn.execute("SELECT * FROM sprint_contracts WHERE id = ?", (latest["id"],)).fetchone()
        else:
            ver = (int(latest["version"]) + 1) if latest else 1
            cid = "ctr_" + uuid.uuid4().hex[:10]
            chash = compute_contract_hash(cid, ver, criteria)
            log = [{"ts": now, "actor": "researcher", "note": note.strip() or f"创建验收契约 v{ver}"}]
            conn.execute(
                """
                INSERT INTO sprint_contracts
                (id, sprint_id, version, revision, contract_hash, criteria_json, negotiation_log_json, status, created_at, updated_at)
                VALUES (?, ?, ?, 1, ?, ?, ?, ?, ?, ?)
                """,
                (cid, sprint_id, ver, chash, json.dumps(criteria, ensure_ascii=False), json.dumps(log, ensure_ascii=False), st, now, now),
            )
            row = conn.execute("SELECT * FROM sprint_contracts WHERE id = ?", (cid,)).fetchone()
        s_row = conn.execute("SELECT mission_id, status FROM mission_sprints WHERE id = ?", (sprint_id,)).fetchone()
        if s_row:
            if s_row["status"] == "pending":
                conn.execute("UPDATE mission_sprints SET status = 'contract_draft', updated_at = ? WHERE id = ?", (now, sprint_id))
            conn.execute("UPDATE research_missions SET updated_at = ? WHERE id = ?", (now, s_row["mission_id"]))
        return _contract_dict(row)


def list_sprint_attempts(sprint_id: str) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM sprint_attempts WHERE sprint_id = ? ORDER BY attempt_number ASC, created_at ASC",
            (sprint_id,),
        ).fetchall()
        return [_attempt_dict(r) for r in rows]


def get_sprint_attempt(attempt_id: str) -> dict[str, Any] | None:
    if not attempt_id:
        return None
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM sprint_attempts WHERE id = ?", (attempt_id,)).fetchone()
        return _attempt_dict(row) if row else None


def create_sprint_attempt(
    *,
    project_id: str,
    mission_id: str,
    sprint_id: str,
    attempt_number: int,
    contract_snapshot: dict[str, Any],
    conversation_id: str,
    workspace_baseline: dict[str, Any] | None = None,
    extra_instruction: str = "",
    status: str = "launching",
) -> dict[str, Any]:
    aid = "att_" + uuid.uuid4().hex[:10]
    now = _now()
    snap = dict(contract_snapshot or {})
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO sprint_attempts
            (id, project_id, mission_id, sprint_id, attempt_number,
             contract_id, contract_version, contract_revision, contract_hash, contract_snapshot_json,
             conversation_id, run_id, user_message_id, assistant_message_id,
             status, error_detail, result_summary, artifacts_json, workspace_baseline_json,
             extra_instruction, started_at, finished_at, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', '', '', ?, '', '', '[]', ?, ?, ?, 0, ?, ?)
            """,
            (
                aid,
                project_id,
                mission_id,
                sprint_id,
                max(1, int(attempt_number)),
                str(snap.get("id") or ""),
                int(snap.get("version") or 1),
                int(snap.get("revision") or 1),
                str(snap.get("contract_hash") or ""),
                json.dumps(snap, ensure_ascii=False),
                conversation_id,
                status,
                json.dumps(workspace_baseline or {}, ensure_ascii=False),
                (extra_instruction or "").strip()[:2000],
                now,
                now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM sprint_attempts WHERE id = ?", (aid,)).fetchone()
        return _attempt_dict(row)


def update_sprint_attempt(attempt_id: str, **fields: Any) -> dict[str, Any] | None:
    allowed = {
        "run_id",
        "user_message_id",
        "assistant_message_id",
        "status",
        "error_detail",
        "result_summary",
        "artifacts",
        "finished_at",
    }
    valid_st = {
        "launching",
        "running",
        "completed",
        "failed",
        "stopped",
        "needs_api_key",
        "interrupted",
        "missing_record",
        "launch_failed",
    }
    updates: list[str] = []
    params: list[Any] = []
    for k, v in fields.items():
        if k not in allowed or v is None:
            continue
        if k == "status":
            if str(v) not in valid_st:
                continue
            updates.append("status = ?")
            params.append(str(v))
        elif k == "artifacts":
            updates.append("artifacts_json = ?")
            params.append(json.dumps(list(v)[:60], ensure_ascii=False))
        elif k == "finished_at":
            updates.append("finished_at = ?")
            params.append(float(v))
        elif k == "result_summary":
            updates.append("result_summary = ?")
            params.append(str(v)[:1000])
        elif k == "error_detail":
            updates.append("error_detail = ?")
            params.append(str(v)[:800])
        else:
            updates.append(f"{k} = ?")
            params.append(str(v).strip()[:200])
    if not updates:
        return get_sprint_attempt(attempt_id)
    now = _now()
    updates.append("updated_at = ?")
    params.append(now)
    params.append(attempt_id)
    with get_conn() as conn:
        conn.execute(f"UPDATE sprint_attempts SET {', '.join(updates)} WHERE id = ?", params)
        row = conn.execute("SELECT * FROM sprint_attempts WHERE id = ?", (attempt_id,)).fetchone()
        return _attempt_dict(row) if row else None


def add_sprint_evaluation(
    *,
    sprint_id: str,
    contract_id: str,
    attempt_number: int,
    attempt_id: str = "",
    contract_version: int = 1,
    contract_revision: int = 1,
    contract_hash: str = "",
    contract_snapshot: dict[str, Any] | None = None,
    generator_conversation_id: str = "",
    evaluator_conversation_id: str = "",
    run_id: str = "",
    assistant_message_id: str = "",
    artifacts: list[str] | None = None,
    grades: list[dict[str, Any]],
    overall_score: float,
    overall_passed: bool,
    feedback_summary: str = "",
    evaluator_mode: str = "deterministic_audit",
) -> dict[str, Any]:
    eid = "evl_" + uuid.uuid4().hex[:10]
    now = _now()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO sprint_evaluations
            (id, sprint_id, contract_id, attempt_number, attempt_id,
             contract_version, contract_revision, contract_hash, contract_snapshot_json,
             generator_conversation_id, evaluator_conversation_id, run_id, assistant_message_id, artifacts_json,
             grades_json, overall_score, overall_passed, feedback_summary, evaluator_mode, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                eid,
                sprint_id,
                contract_id,
                max(1, int(attempt_number)),
                attempt_id,
                int(contract_version or 1),
                int(contract_revision or 1),
                contract_hash or "",
                json.dumps(contract_snapshot or {}, ensure_ascii=False),
                generator_conversation_id,
                evaluator_conversation_id,
                run_id,
                assistant_message_id,
                json.dumps(list(artifacts or [])[:60], ensure_ascii=False),
                json.dumps(grades, ensure_ascii=False),
                round(float(overall_score), 2),
                1 if overall_passed else 0,
                (feedback_summary or "").strip()[:3000],
                evaluator_mode,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM sprint_evaluations WHERE id = ?", (eid,)).fetchone()
        return _evaluation_dict(row)


def commit_sprint_evaluation_atomic(
    *,
    sprint_id: str,
    mission_id: str,
    expected_contract_id: str,
    expected_contract_version: int,
    expected_contract_revision: int,
    expected_contract_hash: str,
    expected_attempt_id: str,
    require_attempt_unchanged: bool,
    contract_snapshot: dict[str, Any],
    attempt_number: int,
    generator_conversation_id: str,
    run_id: str,
    assistant_message_id: str,
    artifacts: list[str],
    grades: list[dict[str, Any]],
    overall_score: float,
    overall_passed: bool,
    can_promote: bool,
    next_sprint_status: str,
    feedback_summary: str,
    evaluator_mode: str,
) -> dict[str, Any]:
    """Atomically revalidate contract/attempt/duplicate-pass invariants and commit evaluation + sprint state."""
    eid = "evl_" + uuid.uuid4().hex[:10]
    now = _now()
    ensure_directories()
    conn = sqlite3.connect(str(DB_PATH), timeout=30.0, check_same_thread=False, isolation_level=None)
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("BEGIN IMMEDIATE")

        s_row = conn.execute("SELECT * FROM mission_sprints WHERE id = ?", (sprint_id,)).fetchone()
        if not s_row:
            raise LookupError("找不到该冲刺阶段（Sprint）。")
        if s_row["status"] == "running":
            raise SprintCommitConflictError("评审期间已启动新的冲刺执行，旧评审结果不得写入。")

        c_row = conn.execute(
            "SELECT * FROM sprint_contracts WHERE sprint_id = ? ORDER BY version DESC LIMIT 1",
            (sprint_id,),
        ).fetchone()
        if not c_row:
            raise SprintCommitConflictError("验收契约已不存在，无法写入评审结果。")
        cur_ctr = _contract_dict(c_row)
        if (
            cur_ctr["id"] != expected_contract_id
            or int(cur_ctr["version"]) != int(expected_contract_version)
            or int(cur_ctr["revision"]) != int(expected_contract_revision)
            or cur_ctr["contract_hash"] != expected_contract_hash
        ):
            raise SprintCommitConflictError("评审期间验收契约已被修改或重新签署，旧评审结果已丢弃，请按新契约重新执行。")

        a_row = conn.execute(
            "SELECT * FROM sprint_attempts WHERE sprint_id = ? ORDER BY attempt_number DESC, created_at DESC LIMIT 1",
            (sprint_id,),
        ).fetchone()
        cur_latest_aid = a_row["id"] if a_row else ""
        if require_attempt_unchanged and cur_latest_aid != expected_attempt_id:
            raise SprintCommitConflictError("评审期间已产生新的冲刺尝试，旧评审结果不得覆盖当前尝试。")
        if a_row and a_row["status"] in {"launching", "running"}:
            raise SprintCommitConflictError("评审期间冲刺已进入运行状态，旧评审结果不得写入。")

        # Duplicate / parallel passing verdict idempotency guard
        if overall_passed and can_promote:
            already_passed_same = False
            if expected_attempt_id:
                dup = conn.execute(
                    """
                    SELECT id FROM sprint_evaluations
                    WHERE sprint_id = ? AND attempt_id = ? AND overall_passed = 1
                    LIMIT 1
                    """,
                    (sprint_id, expected_attempt_id),
                ).fetchone()
                if dup is not None or (
                    s_row["status"] == "passed"
                    and (s_row["passed_attempt_id"] or "") == expected_attempt_id
                ):
                    already_passed_same = True
            else:
                dup = conn.execute(
                    """
                    SELECT id FROM sprint_evaluations
                    WHERE sprint_id = ? AND contract_id = ? AND contract_revision = ? AND overall_passed = 1
                    LIMIT 1
                    """,
                    (sprint_id, expected_contract_id, int(expected_contract_revision)),
                ).fetchone()
                if dup is not None or (
                    s_row["status"] == "passed"
                    and (s_row["passed_contract_hash"] or "") == expected_contract_hash
                ):
                    already_passed_same = True
            if already_passed_same:
                raise SprintCommitConflictError("本次冲刺尝试已通过验收，重复提交已忽略且不会重复写卡或触发钩子。")

        conn.execute(
            """
            INSERT INTO sprint_evaluations
            (id, sprint_id, contract_id, attempt_number, attempt_id,
             contract_version, contract_revision, contract_hash, contract_snapshot_json,
             generator_conversation_id, evaluator_conversation_id, run_id, assistant_message_id, artifacts_json,
             grades_json, overall_score, overall_passed, feedback_summary, evaluator_mode, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, '', ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                eid,
                sprint_id,
                expected_contract_id,
                max(1, int(attempt_number)),
                expected_attempt_id,
                int(expected_contract_version),
                int(expected_contract_revision),
                expected_contract_hash,
                json.dumps(contract_snapshot or {}, ensure_ascii=False),
                generator_conversation_id,
                run_id,
                assistant_message_id,
                json.dumps(list(artifacts or [])[:60], ensure_ascii=False),
                json.dumps(grades, ensure_ascii=False),
                round(float(overall_score), 2),
                1 if overall_passed else 0,
                (feedback_summary or "").strip()[:3000],
                evaluator_mode,
                now,
            ),
        )

        if can_promote and overall_passed:
            conn.execute(
                """
                UPDATE mission_sprints
                SET status = 'passed',
                    passed_attempt_id = ?,
                    passed_evaluation_id = ?,
                    passed_contract_hash = ?,
                    updated_at = ?
                WHERE id = ?
                """,
                (expected_attempt_id, eid, expected_contract_hash, now, sprint_id),
            )
            # Check if all sprints in this mission are now passed
            rem = conn.execute(
                "SELECT COUNT(*) AS cnt FROM mission_sprints WHERE mission_id = ? AND status != 'passed'",
                (mission_id,),
            ).fetchone()
            if rem and int(rem["cnt"]) == 0:
                conn.execute(
                    "UPDATE research_missions SET status = 'completed', updated_at = ? WHERE id = ? AND status = 'active'",
                    (now, mission_id),
                )
        else:
            safe_status = next_sprint_status if next_sprint_status in {
                "pending", "contract_draft", "running", "evaluating", "needs_rework", "failed"
            } else "needs_rework"
            conn.execute(
                "UPDATE mission_sprints SET status = ?, updated_at = ? WHERE id = ?",
                (safe_status, now, sprint_id),
            )
        conn.execute("UPDATE research_missions SET updated_at = ? WHERE id = ?", (now, mission_id))
        ev_row = conn.execute("SELECT * FROM sprint_evaluations WHERE id = ?", (eid,)).fetchone()
        conn.execute("COMMIT")
        return _evaluation_dict(ev_row)
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        conn.close()


# ---- Round 5C: Scientific Plan Weave (Protocol Inline Annotations & DAG Blocks) ----

def _plan_dict(row: sqlite3.Row) -> dict[str, Any]:
    blocks = json.loads(row["blocks_json"] or "[]")
    annotations = json.loads(row["annotations_json"] or "[]")
    revisions = json.loads(row["revisions_json"] or "[]")
    open_ann = sum(1 for a in annotations if a.get("status") != "resolved")
    passed_blk = sum(1 for b in blocks if b.get("status") == "passed")
    return {
        "id": row["id"],
        "project_id": row["project_id"],
        "conversation_id": row["conversation_id"],
        "title": row["title"],
        "goal": row["goal"],
        "status": row["status"],
        "version": int(row["version"]),
        "plan_md": row["plan_md"],
        "blocks": blocks,
        "annotations": annotations,
        "revisions": revisions,
        "disk_dir": row["disk_dir"],
        "stats": {
            "total_blocks": len(blocks),
            "passed_blocks": passed_blk,
            "open_annotations": open_ann,
            "total_annotations": len(annotations),
        },
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_research_plans(project_id: str | None = None) -> list[dict[str, Any]]:
    with get_conn() as conn:
        if project_id and project_id != "all":
            rows = conn.execute(
                "SELECT * FROM research_plans WHERE project_id = ? ORDER BY updated_at DESC",
                (project_id,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM research_plans ORDER BY updated_at DESC").fetchall()
        return [_plan_dict(r) for r in rows]


def get_research_plan(plan_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM research_plans WHERE id = ?", (plan_id,)).fetchone()
        return _plan_dict(row) if row else None


def create_research_plan(
    *,
    project_id: str = "default",
    conversation_id: str = "",
    title: str,
    goal: str = "",
    plan_md: str = "",
    blocks: list[dict[str, Any]] | None = None,
    disk_dir: str = "",
) -> dict[str, Any]:
    pl_id = "pln_" + uuid.uuid4().hex[:10]
    pid = project_id if project_id and project_id != "all" else "default"
    now = _now()
    revisions = [{"version": 1, "ts": now, "summary": "初始实验方案与 DAG 计划创建"}]
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO research_plans
            (id, project_id, conversation_id, title, goal, status, version, plan_md,
             blocks_json, annotations_json, revisions_json, disk_dir, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, 'draft', 1, ?, ?, '[]', ?, ?, ?, ?)
            """,
            (
                pl_id,
                pid,
                conversation_id,
                (title or "科研实验方案").strip()[:160],
                (goal or "").strip()[:2000],
                plan_md or "",
                json.dumps(blocks or [], ensure_ascii=False),
                json.dumps(revisions, ensure_ascii=False),
                disk_dir,
                now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM research_plans WHERE id = ?", (pl_id,)).fetchone()
        return _plan_dict(row)


def update_research_plan(plan_id: str, **fields: Any) -> dict[str, Any] | None:
    allowed = {"title", "goal", "status", "version", "plan_md", "blocks", "annotations", "revisions", "disk_dir", "conversation_id"}
    updates: list[str] = []
    params: list[Any] = []
    for k, v in fields.items():
        if k not in allowed or v is None:
            continue
        if k in {"blocks", "annotations", "revisions"}:
            updates.append(f"{k}_json = ?")
            params.append(json.dumps(v, ensure_ascii=False))
        elif k == "version":
            updates.append("version = ?")
            params.append(max(1, int(v)))
        elif k == "status":
            if str(v) not in {"draft", "in_review", "approved", "executing", "completed", "archived"}:
                continue
            updates.append("status = ?")
            params.append(str(v))
        else:
            updates.append(f"{k} = ?")
            params.append(str(v))
    if not updates:
        return get_research_plan(plan_id)
    updates.append("updated_at = ?")
    params.append(_now())
    params.append(plan_id)
    with get_conn() as conn:
        conn.execute(f"UPDATE research_plans SET {', '.join(updates)} WHERE id = ?", params)
        row = conn.execute("SELECT * FROM research_plans WHERE id = ?", (plan_id,)).fetchone()
        return _plan_dict(row) if row else None


def delete_research_plan(plan_id: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM research_plans WHERE id = ?", (plan_id,))
        return cur.rowcount > 0


# ---- Round 5D: MCP Servers, Write-Only Secrets Vault, Usage Telemetry & Lifecycle Hooks ----

def _mcp_server_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "description": row["description"],
        "transport": row["transport"],
        "command": row["command"],
        "args": json.loads(row["args_json"] or "[]"),
        "url": row["url"],
        "headers": json.loads(row["headers_json"] or "{}"),
        "env": json.loads(row["env_json"] or "{}"),
        "enabled": bool(row["enabled"]),
        "status": row["status"],
        "tools": json.loads(row["tools_json"] or "[]"),
        "last_error": row["last_error"],
        "last_connected_at": float(row["last_connected_at"] or 0),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_mcp_servers() -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM mcp_servers ORDER BY created_at DESC").fetchall()
        return [_mcp_server_dict(r) for r in rows]


def get_mcp_server(server_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM mcp_servers WHERE id = ?", (server_id,)).fetchone()
        return _mcp_server_dict(row) if row else None


def create_mcp_server(
    *,
    name: str,
    description: str = "",
    transport: str = "stdio",
    command: str = "",
    args: list[str] | None = None,
    url: str = "",
    headers: dict[str, str] | None = None,
    env: dict[str, str] | None = None,
    enabled: bool = True,
) -> dict[str, Any]:
    sid = "mcp_" + uuid.uuid4().hex[:10]
    tr = transport if transport in {"stdio", "http", "sse"} else "stdio"
    now = _now()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO mcp_servers
            (id, name, description, transport, command, args_json, url, headers_json, env_json,
             enabled, status, tools_json, last_error, last_connected_at, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'disconnected', '[]', '', 0, ?, ?)
            """,
            (
                sid,
                (name or "MCP Server").strip()[:80],
                (description or "").strip()[:300],
                tr,
                (command or "").strip()[:300],
                json.dumps(args or [], ensure_ascii=False),
                (url or "").strip()[:500],
                json.dumps(headers or {}, ensure_ascii=False),
                json.dumps(env or {}, ensure_ascii=False),
                1 if enabled else 0,
                now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM mcp_servers WHERE id = ?", (sid,)).fetchone()
        return _mcp_server_dict(row)


def update_mcp_server(server_id: str, **fields: Any) -> dict[str, Any] | None:
    allowed = {
        "name",
        "description",
        "transport",
        "command",
        "args",
        "url",
        "headers",
        "env",
        "enabled",
        "status",
        "tools",
        "last_error",
        "last_connected_at",
    }
    updates: list[str] = []
    params: list[Any] = []
    for k, v in fields.items():
        if k not in allowed or v is None:
            continue
        if k in {"args", "headers", "env", "tools"}:
            updates.append(f"{k}_json = ?")
            params.append(json.dumps(v, ensure_ascii=False))
        elif k == "enabled":
            updates.append("enabled = ?")
            params.append(1 if v else 0)
        elif k == "last_connected_at":
            updates.append("last_connected_at = ?")
            params.append(float(v))
        else:
            updates.append(f"{k} = ?")
            params.append(str(v).strip()[:1200])
    if not updates:
        return get_mcp_server(server_id)
    updates.append("updated_at = ?")
    params.append(_now())
    params.append(server_id)
    with get_conn() as conn:
        conn.execute(f"UPDATE mcp_servers SET {', '.join(updates)} WHERE id = ?", params)
        row = conn.execute("SELECT * FROM mcp_servers WHERE id = ?", (server_id,)).fetchone()
        return _mcp_server_dict(row) if row else None


def delete_mcp_server(server_id: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM mcp_servers WHERE id = ?", (server_id,))
        return cur.rowcount > 0


def list_secrets_meta() -> list[dict[str, Any]]:
    """STRICT WRITE-ONLY: returns metadata ONLY, never encrypted or plaintext secret values."""
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT name, note, inject_env, scope, value_length, created_at, updated_at FROM secrets_vault ORDER BY name ASC"
        ).fetchall()
        return [
            {
                "name": r["name"],
                "note": r["note"],
                "inject_env": bool(r["inject_env"]),
                "scope": r["scope"],
                "value_length": int(r["value_length"]),
                "created_at": r["created_at"],
                "updated_at": r["updated_at"],
            }
            for r in rows
        ]


def list_secrets_raw() -> list[dict[str, Any]]:
    """Server-side internal use ONLY for vault decryption/injection."""
    with get_conn() as conn:
        rows = conn.execute("SELECT * FROM secrets_vault ORDER BY name ASC").fetchall()
        return [dict(r) for r in rows]


def upsert_secret_row(
    *,
    name: str,
    encrypted_value: str,
    value_length: int,
    note: str = "",
    inject_env: bool = True,
    scope: str = "all",
) -> dict[str, Any]:
    now = _now()
    sc = scope if scope in {"all", "mcp", "hooks", "tools"} else "all"
    with get_conn() as conn:
        existing = conn.execute("SELECT created_at FROM secrets_vault WHERE name = ?", (name,)).fetchone()
        created = float(existing["created_at"]) if existing else now
        conn.execute(
            """
            INSERT INTO secrets_vault (name, encrypted_value, note, inject_env, scope, value_length, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(name) DO UPDATE SET
                encrypted_value = excluded.encrypted_value,
                note = excluded.note,
                inject_env = excluded.inject_env,
                scope = excluded.scope,
                value_length = excluded.value_length,
                updated_at = excluded.updated_at
            """,
            (name, encrypted_value, note.strip()[:300], 1 if inject_env else 0, sc, int(value_length), created, now),
        )
        return {
            "name": name,
            "note": note.strip()[:300],
            "inject_env": bool(inject_env),
            "scope": sc,
            "value_length": int(value_length),
            "created_at": created,
            "updated_at": now,
        }


def delete_secret_row(name: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM secrets_vault WHERE name = ?", (name,))
        return cur.rowcount > 0


def record_usage_log(
    *,
    source: str = "native",
    provider: str = "openai",
    model: str = "",
    purpose: str = "chat",
    conversation_id: str = "",
    project_id: str = "default",
    prompt_tokens: int = 0,
    completion_tokens: int = 0,
    total_tokens: int = 0,
    estimated_cost_usd: float = 0.0,
    latency_ms: int = 0,
    masked_count: int = 0,
    is_local: bool = False,
) -> dict[str, Any]:
    uid = "usg_" + uuid.uuid4().hex[:10]
    now = _now()
    tot = int(total_tokens) or (int(prompt_tokens) + int(completion_tokens))
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO usage_logs
            (id, source, provider, model, purpose, conversation_id, project_id,
             prompt_tokens, completion_tokens, total_tokens, estimated_cost_usd,
             latency_ms, masked_count, is_local, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                uid,
                source[:32],
                provider[:32],
                model[:120],
                purpose[:40],
                conversation_id[:64],
                project_id[:64],
                max(0, int(prompt_tokens)),
                max(0, int(completion_tokens)),
                max(0, tot),
                round(max(0.0, float(estimated_cost_usd)), 6),
                max(0, int(latency_ms)),
                max(0, int(masked_count)),
                1 if is_local else 0,
                now,
            ),
        )
    return {"id": uid, "total_tokens": tot, "estimated_cost_usd": round(max(0.0, float(estimated_cost_usd)), 6), "created_at": now}


def list_usage_logs(days: int = 30, limit: int = 500) -> list[dict[str, Any]]:
    cutoff = _now() - max(1, min(365, int(days))) * 86400
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM usage_logs WHERE created_at >= ? ORDER BY created_at DESC LIMIT ?",
            (cutoff, max(1, min(2000, int(limit)))),
        ).fetchall()
        return [
            {
                "id": r["id"],
                "source": r["source"],
                "provider": r["provider"],
                "model": r["model"],
                "purpose": r["purpose"],
                "conversation_id": r["conversation_id"],
                "project_id": r["project_id"],
                "prompt_tokens": int(r["prompt_tokens"]),
                "completion_tokens": int(r["completion_tokens"]),
                "total_tokens": int(r["total_tokens"]),
                "estimated_cost_usd": float(r["estimated_cost_usd"]),
                "latency_ms": int(r["latency_ms"]),
                "masked_count": int(r["masked_count"]),
                "is_local": bool(r["is_local"]),
                "created_at": r["created_at"],
            }
            for r in rows
        ]


def clear_usage_logs() -> int:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM usage_logs")
        return cur.rowcount


def _hook_dict(row: sqlite3.Row) -> dict[str, Any]:
    return {
        "id": row["id"],
        "name": row["name"],
        "event": row["event"],
        "command": row["command"],
        "matcher": row["matcher"],
        "timeout_sec": int(row["timeout_sec"]),
        "enabled": bool(row["enabled"]),
        "fail_open": bool(row["fail_open"]),
        "last_status": row["last_status"],
        "last_output": row["last_output"],
        "last_run_at": float(row["last_run_at"] or 0),
        "created_at": row["created_at"],
        "updated_at": row["updated_at"],
    }


def list_lifecycle_hooks(event: str | None = None) -> list[dict[str, Any]]:
    with get_conn() as conn:
        if event:
            rows = conn.execute(
                "SELECT * FROM lifecycle_hooks WHERE event = ? ORDER BY created_at ASC",
                (event,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM lifecycle_hooks ORDER BY created_at DESC").fetchall()
        return [_hook_dict(r) for r in rows]


def get_lifecycle_hook(hook_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        row = conn.execute("SELECT * FROM lifecycle_hooks WHERE id = ?", (hook_id,)).fetchone()
        return _hook_dict(row) if row else None


def create_lifecycle_hook(
    *,
    name: str,
    event: str,
    command: str,
    matcher: str = "",
    timeout_sec: int = 20,
    enabled: bool = True,
    fail_open: bool = True,
) -> dict[str, Any]:
    hid = "hok_" + uuid.uuid4().hex[:10]
    ev = event if event in {"pre_turn", "post_turn", "pre_tool", "post_tool", "post_sprint_pass"} else "post_turn"
    now = _now()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO lifecycle_hooks
            (id, name, event, command, matcher, timeout_sec, enabled, fail_open,
             last_status, last_output, last_run_at, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, '', '', 0, ?, ?)
            """,
            (
                hid,
                (name or "科研钩子").strip()[:100],
                ev,
                command.strip()[:1200],
                (matcher or "").strip()[:160],
                max(2, min(60, int(timeout_sec))),
                1 if enabled else 0,
                1 if fail_open else 0,
                now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM lifecycle_hooks WHERE id = ?", (hid,)).fetchone()
        return _hook_dict(row)


def update_lifecycle_hook(hook_id: str, **fields: Any) -> dict[str, Any] | None:
    allowed = {"name", "event", "command", "matcher", "timeout_sec", "enabled", "fail_open", "last_status", "last_output", "last_run_at"}
    updates: list[str] = []
    params: list[Any] = []
    for k, v in fields.items():
        if k not in allowed or v is None:
            continue
        if k in {"enabled", "fail_open"}:
            updates.append(f"{k} = ?")
            params.append(1 if v else 0)
        elif k == "timeout_sec":
            updates.append("timeout_sec = ?")
            params.append(max(2, min(60, int(v))))
        elif k == "last_run_at":
            updates.append("last_run_at = ?")
            params.append(float(v))
        else:
            updates.append(f"{k} = ?")
            params.append(str(v)[:2000])
    if not updates:
        return get_lifecycle_hook(hook_id)
    updates.append("updated_at = ?")
    params.append(_now())
    params.append(hook_id)
    with get_conn() as conn:
        conn.execute(f"UPDATE lifecycle_hooks SET {', '.join(updates)} WHERE id = ?", params)
        row = conn.execute("SELECT * FROM lifecycle_hooks WHERE id = ?", (hook_id,)).fetchone()
        return _hook_dict(row) if row else None


def delete_lifecycle_hook(hook_id: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute("DELETE FROM lifecycle_hooks WHERE id = ?", (hook_id,))
        return cur.rowcount > 0


# ---- Batch D: Literature Replication Traceable Runs ----

def _replication_run_dict(row: sqlite3.Row) -> dict[str, Any]:
    d = dict(row)
    d["offline_cache"] = bool(d.get("offline_cache"))
    d["record"] = json.loads(d.pop("record_json", "{}") or "{}")
    d["legacy"] = False
    return d


def upsert_replication_run(
    *,
    run_id: str | None = None,
    project_id: str,
    conversation_id: str,
    assistant_message_id: str = "",
    source_run_id: str = "",
    method: str = "",
    effective_method: str = "",
    status: str = "partial",
    offline_cache: bool = False,
    paper_ref: str = "",
    paper_sha256: str = "",
    data_ref: str = "",
    data_sha256: str = "",
    folder: str = "",
    run_folder: str = "",
    record: dict[str, Any] | None = None,
) -> dict[str, Any]:
    now = _now()
    rec_json = json.dumps(record or {}, ensure_ascii=False)
    with get_conn() as conn:
        existing = None
        if run_id:
            existing = conn.execute("SELECT id, created_at FROM replication_runs WHERE id = ?", (run_id,)).fetchone()
        elif source_run_id:
            existing = conn.execute(
                "SELECT id, created_at FROM replication_runs WHERE project_id = ? AND source_run_id = ?",
                (project_id, source_run_id),
            ).fetchone()
        rid = existing["id"] if existing else (run_id or ("rep_" + uuid.uuid4().hex[:12]))
        created_at = float(existing["created_at"]) if existing else now
        if existing:
            conn.execute(
                """
                UPDATE replication_runs
                SET conversation_id = ?, assistant_message_id = ?, source_run_id = ?,
                    method = ?, effective_method = ?, status = ?, offline_cache = ?,
                    paper_ref = ?, paper_sha256 = ?, data_ref = ?, data_sha256 = ?,
                    folder = ?, run_folder = ?, record_json = ?, updated_at = ?
                WHERE id = ?
                """,
                (
                    conversation_id,
                    assistant_message_id,
                    source_run_id,
                    method,
                    effective_method,
                    status,
                    1 if offline_cache else 0,
                    paper_ref[:400],
                    paper_sha256[:128],
                    data_ref[:400],
                    data_sha256[:128],
                    folder[:300],
                    run_folder[:300],
                    rec_json,
                    now,
                    rid,
                ),
            )
        else:
            conn.execute(
                """
                INSERT INTO replication_runs
                (id, project_id, conversation_id, assistant_message_id, source_run_id,
                 method, effective_method, status, offline_cache, paper_ref, paper_sha256,
                 data_ref, data_sha256, folder, run_folder, record_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rid,
                    project_id,
                    conversation_id,
                    assistant_message_id,
                    source_run_id,
                    method,
                    effective_method,
                    status,
                    1 if offline_cache else 0,
                    paper_ref[:400],
                    paper_sha256[:128],
                    data_ref[:400],
                    data_sha256[:128],
                    folder[:300],
                    run_folder[:300],
                    rec_json,
                    created_at,
                    now,
                ),
            )
        row = conn.execute("SELECT * FROM replication_runs WHERE id = ?", (rid,)).fetchone()
        return _replication_run_dict(row)


def get_replication_run(run_id: str, *, project_id: str | None = None) -> dict[str, Any] | None:
    with get_conn() as conn:
        if project_id is not None:
            row = conn.execute(
                "SELECT * FROM replication_runs WHERE id = ? AND project_id = ?",
                (run_id, project_id),
            ).fetchone()
        else:
            row = conn.execute("SELECT * FROM replication_runs WHERE id = ?", (run_id,)).fetchone()
        return _replication_run_dict(row) if row else None


def find_replication_run_by_source(project_id: str, source_run_id: str) -> dict[str, Any] | None:
    if not source_run_id:
        return None
    with get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM replication_runs WHERE project_id = ? AND source_run_id = ?",
            (project_id, source_run_id),
        ).fetchone()
        return _replication_run_dict(row) if row else None


def list_replication_runs(project_id: str, limit: int = 100) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM replication_runs WHERE project_id = ? ORDER BY created_at DESC LIMIT ?",
            (project_id, max(1, min(500, int(limit)))),
        ).fetchall()
        return [_replication_run_dict(r) for r in rows]


_LITERATURE_SOURCE_TYPES = {"search", "upload", "zotero", "citation_expand"}
_LITERATURE_FULLTEXT_STATUSES = {"none", "abstract_only", "indexed", "failed"}


def _json_list(value: Any, default: list[Any] | None = None) -> str:
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError):
            parsed = default or []
    else:
        parsed = value
    if not isinstance(parsed, list):
        parsed = default or []
    return json.dumps(parsed, ensure_ascii=False)


def _json_object(value: Any) -> str:
    if isinstance(value, str):
        try:
            parsed = json.loads(value)
        except (TypeError, ValueError):
            parsed = {}
    else:
        parsed = value
    if not isinstance(parsed, dict):
        parsed = {}
    return json.dumps(parsed, ensure_ascii=False)


def _decode_json(value: str, fallback: Any) -> Any:
    try:
        return json.loads(value)
    except (TypeError, ValueError):
        return fallback


def _literature_paper_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if not row:
        return None
    item = dict(row)
    item["authors"] = _decode_json(item.pop("authors_json", "[]"), [])
    item["tags"] = _decode_json(item.pop("tags_json", "[]"), [])
    return item


def _chunk_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    return dict(row) if row else None


def _matrix_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if not row:
        return None
    item = dict(row)
    item["columns"] = _decode_json(item.pop("columns_json", "[]"), [])
    item["rows"] = _decode_json(item.pop("rows_json", "[]"), [])
    item["verification_summary"] = _decode_json(item.pop("verification_summary_json", "{}"), {})
    return item


def _literature_identifier(value: Any) -> str:
    return re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", str(value or "").strip(), flags=re.I).rstrip(".,;)").casefold()


def _literature_title_key(value: Any) -> str:
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", str(value or "").casefold())


def _literature_tokens(value: Any) -> list[str]:
    return re.findall(r"[A-Za-z0-9_]+|[\u4e00-\u9fff]", str(value or "").casefold())


def _contains_cjk(value: Any) -> bool:
    return bool(re.search(r"[\u3400-\u9fff\uf900-\ufaff]", str(value or "")))


def _cjk_runs(value: Any) -> list[str]:
    return re.findall(r"[\u3400-\u9fff\uf900-\ufaff]+", str(value or ""))


def _cjk_bigrams(value: Any) -> list[str]:
    grams: list[str] = []
    for run in _cjk_runs(value):
        if len(run) == 1:
            grams.append(run)
        else:
            for idx in range(len(run) - 1):
                grams.append(run[idx : idx + 2])
    return grams


def _literature_search_terms(value: Any) -> list[str]:
    lowered = str(value or "").casefold()
    latin = re.findall(r"[a-z0-9_]+", lowered)
    return latin + _cjk_bigrams(lowered)


def _attach_fulltext_pages(conn: sqlite3.Connection, papers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    if not papers:
        return papers
    paper_ids = list(dict.fromkeys(str(p.get("id") or "") for p in papers if p.get("id")))
    counts: dict[tuple[str, str], int] = {}
    batch_size = 500
    for start in range(0, len(paper_ids), batch_size):
        batch = paper_ids[start : start + batch_size]
        placeholders = ",".join("?" for _ in batch)
        rows = conn.execute(
            f"""
            SELECT project_id, paper_id, COUNT(DISTINCT page_number) AS fulltext_pages
            FROM paper_chunks
            WHERE source_scope = 'fulltext' AND page_number > 0 AND paper_id IN ({placeholders})
            GROUP BY project_id, paper_id
            """,
            batch,
        ).fetchall()
        for row in rows:
            counts[(str(row["project_id"]), str(row["paper_id"]))] = int(row["fulltext_pages"] or 0)
    for paper in papers:
        key = (str(paper.get("project_id") or ""), str(paper.get("id") or ""))
        paper["fulltext_pages"] = int(counts.get(key, 0))
    return papers


def _literature_fts_virtual(conn: sqlite3.Connection) -> bool:
    row = conn.execute(
        "SELECT type, sql FROM sqlite_master WHERE name = 'paper_chunks_fts'"
    ).fetchone()
    return bool(row and row["type"] == "table" and "fts5" in str(row["sql"] or "").casefold())


def _ensure_literature_fts(conn: sqlite3.Connection) -> bool:
    if _literature_fts_virtual(conn):
        return True
    row = conn.execute("SELECT type FROM sqlite_master WHERE name = 'paper_chunks_fts'").fetchone()
    if row:
        return False
    try:
        conn.execute(
            """
            CREATE VIRTUAL TABLE paper_chunks_fts USING fts5(
                text,
                chunk_id UNINDEXED,
                paper_id UNINDEXED,
                project_id UNINDEXED,
                page_number UNINDEXED,
                section UNINDEXED,
                source_scope UNINDEXED,
                tokenize = 'unicode61 remove_diacritics 0'
            )
            """
        )
        return True
    except sqlite3.OperationalError:
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS paper_chunks_fts (
                text TEXT NOT NULL,
                chunk_id TEXT PRIMARY KEY,
                paper_id TEXT NOT NULL,
                project_id TEXT NOT NULL,
                page_number INTEGER NOT NULL,
                section TEXT NOT NULL,
                source_scope TEXT NOT NULL
            )
            """
        )
        return False


def upsert_project_paper(project_id: str, paper: dict[str, Any]) -> dict[str, Any]:
    title = str(paper.get("title") or "").strip()[:1000]
    doi = _literature_identifier(paper.get("doi"))
    arxiv_id = str(paper.get("arxiv_id") or "").strip().casefold()
    pmid = str(paper.get("pmid") or "").strip()
    title_key = _literature_title_key(title)
    source_type = str(paper.get("source_type") or "search").strip()
    if source_type not in _LITERATURE_SOURCE_TYPES:
        source_type = "search"
    status = str(paper.get("fulltext_status") or "none").strip()
    if status not in _LITERATURE_FULLTEXT_STATUSES:
        status = "none"
    now = _now()
    def _op() -> dict[str, Any]:
        with get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            _ensure_literature_fts(conn)
            candidates = conn.execute(
                "SELECT * FROM project_papers WHERE project_id = ?", (project_id,)
            ).fetchall()
            existing = None
            requested_id = str(paper.get("id") or "").strip()
            for candidate in candidates:
                candidate_title = _literature_title_key(candidate["title"])
                if requested_id and candidate["id"] == requested_id:
                    existing = candidate
                    break
                if doi and _literature_identifier(candidate["doi"]) == doi:
                    existing = candidate
                    break
                if arxiv_id and str(candidate["arxiv_id"] or "").casefold() == arxiv_id:
                    existing = candidate
                    break
                if title_key and candidate_title == title_key and (
                    not paper.get("year") or not candidate["year"] or int(paper["year"]) == int(candidate["year"])
                ):
                    existing = candidate
                    break
            paper_id = existing["id"] if existing else (requested_id or uuid.uuid4().hex[:16])
            authors = paper.get("authors", paper.get("authors_json", []))
            if not authors and existing:
                authors = _decode_json(existing["authors_json"], [])
            tags = paper.get("tags", paper.get("tags_json", []))
            if not tags and existing:
                tags = _decode_json(existing["tags_json"], [])
            values = {
                "project_id": project_id,
                "title": title or (existing["title"] if existing else "未命名文献"),
                "authors_json": _json_list(authors),
                "year": int(paper["year"]) if paper.get("year") else (existing["year"] if existing else None),
                "journal": str(paper.get("journal") or paper.get("venue") or (existing["journal"] if existing else ""))[:500],
                "doi": doi or (existing["doi"] if existing else ""),
                "arxiv_id": arxiv_id or (existing["arxiv_id"] if existing else ""),
                "pmid": pmid or (existing["pmid"] if existing else ""),
                "openalex_id": str(paper.get("openalex_id") or (existing["openalex_id"] if existing else "")),
                "abstract": str(paper.get("abstract") or (existing["abstract"] if existing else ""))[:10000],
                "cited_by_count": paper.get("cited_by_count", paper.get("citations", existing["cited_by_count"] if existing else None)),
                "oa_pdf_url": str(paper.get("oa_pdf_url") or paper.get("pdf_url") or (existing["oa_pdf_url"] if existing else "")),
                "local_pdf_path": str(paper.get("local_pdf_path") or (existing["local_pdf_path"] if existing else "")),
                "source_type": source_type if not existing or paper.get("source_type") else existing["source_type"],
                "fulltext_status": status if paper.get("fulltext_status") else (existing["fulltext_status"] if existing else status),
                "page_count": int(paper.get("page_count") or (existing["page_count"] if existing else 0)),
                "chunk_count": int(paper.get("chunk_count") or (existing["chunk_count"] if existing else 0)),
                "bibtex_key": str(paper.get("bibtex_key") or (existing["bibtex_key"] if existing else "")),
                "tags_json": _json_list(tags),
                "updated_at": now,
            }
            if existing:
                conn.execute(
                    """
                    UPDATE project_papers SET title=?, authors_json=?, year=?, journal=?, doi=?, arxiv_id=?, pmid=?,
                        openalex_id=?, abstract=?, cited_by_count=?, oa_pdf_url=?, local_pdf_path=?, source_type=?,
                        fulltext_status=?, page_count=?, chunk_count=?, bibtex_key=?, tags_json=?, updated_at=?
                    WHERE id=? AND project_id=?
                    """,
                    (
                        values["title"], values["authors_json"], values["year"], values["journal"], values["doi"],
                        values["arxiv_id"], values["pmid"], values["openalex_id"], values["abstract"],
                        values["cited_by_count"], values["oa_pdf_url"], values["local_pdf_path"], values["source_type"],
                        values["fulltext_status"], values["page_count"], values["chunk_count"], values["bibtex_key"],
                        values["tags_json"], values["updated_at"], paper_id, project_id,
                    ),
                )
            else:
                conn.execute(
                    """
                    INSERT INTO project_papers
                    (id, project_id, title, authors_json, year, journal, doi, arxiv_id, pmid, openalex_id, abstract,
                     cited_by_count, oa_pdf_url, local_pdf_path, source_type, fulltext_status, page_count, chunk_count,
                     bibtex_key, tags_json, created_at, updated_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        paper_id, values["project_id"], values["title"], values["authors_json"], values["year"],
                        values["journal"], values["doi"], values["arxiv_id"], values["pmid"], values["openalex_id"],
                        values["abstract"], values["cited_by_count"], values["oa_pdf_url"], values["local_pdf_path"],
                        values["source_type"], values["fulltext_status"], values["page_count"], values["chunk_count"],
                        values["bibtex_key"], values["tags_json"], now, values["updated_at"],
                    ),
                )
            paper_row = _literature_paper_dict(conn.execute("SELECT * FROM project_papers WHERE id = ?", (paper_id,)).fetchone())
            if paper_row:
                _attach_fulltext_pages(conn, [paper_row])
            assert paper_row is not None
            return paper_row

    return run_with_busy_retry(_op)


def get_project_paper(project_id: str, paper_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        paper = _literature_paper_dict(conn.execute(
            "SELECT * FROM project_papers WHERE project_id = ? AND id = ?", (project_id, paper_id)
        ).fetchone())
        if paper:
            _attach_fulltext_pages(conn, [paper])
        return paper


def get_project_paper_by_id(paper_id: str) -> dict[str, Any] | None:
    with get_conn() as conn:
        paper = _literature_paper_dict(conn.execute(
            "SELECT * FROM project_papers WHERE id = ?", (paper_id,)
        ).fetchone())
        if paper:
            _attach_fulltext_pages(conn, [paper])
        return paper


def count_project_papers(project_id: str, query: str = "") -> int:
    needle = f"%{str(query or '').strip()}%"
    with get_conn() as conn:
        if query and query.strip():
            row = conn.execute(
                """
                SELECT COUNT(*) FROM project_papers
                WHERE project_id = ? AND (title LIKE ? OR doi LIKE ? OR abstract LIKE ? OR journal LIKE ?)
                """,
                (project_id, needle, needle, needle, needle),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT COUNT(*) FROM project_papers WHERE project_id = ?",
                (project_id,),
            ).fetchone()
        return int(row[0]) if row else 0


def list_project_papers(
    project_id: str,
    query: str = "",
    limit: int = 100,
    offset: int = 0,
) -> list[dict[str, Any]]:
    safe_limit = max(1, min(MAX_PROJECT_PAPERS_LIMIT, int(limit)))
    safe_offset = max(0, int(offset))
    needle = f"%{str(query or '').strip()}%"
    with get_conn() as conn:
        if query and query.strip():
            rows = conn.execute(
                """
                SELECT * FROM project_papers
                WHERE project_id = ? AND (title LIKE ? OR doi LIKE ? OR abstract LIKE ? OR journal LIKE ?)
                ORDER BY updated_at DESC, created_at DESC, id DESC LIMIT ? OFFSET ?
                """,
                (project_id, needle, needle, needle, needle, safe_limit, safe_offset),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT * FROM project_papers
                WHERE project_id = ?
                ORDER BY updated_at DESC, created_at DESC, id DESC LIMIT ? OFFSET ?
                """,
                (project_id, safe_limit, safe_offset),
            ).fetchall()
        papers = [p for p in (_literature_paper_dict(row) for row in rows) if p is not None]
        return _attach_fulltext_pages(conn, papers)


def update_project_paper(project_id: str, paper_id: str, **fields: Any) -> dict[str, Any] | None:
    allowed = {
        "abstract", "oa_pdf_url", "local_pdf_path", "source_type", "fulltext_status", "page_count",
        "chunk_count", "bibtex_key", "tags_json", "title", "authors_json", "year", "journal",
    }
    updates = {key: value for key, value in fields.items() if key in allowed}
    if not updates:
        return get_project_paper(project_id, paper_id)
    if "tags_json" in updates:
        updates["tags_json"] = _json_list(updates["tags_json"])
    if "authors_json" in updates:
        updates["authors_json"] = _json_list(updates["authors_json"])
    if "source_type" in updates and updates["source_type"] not in _LITERATURE_SOURCE_TYPES:
        raise ValueError("不支持的文献来源类型。")
    if "fulltext_status" in updates and updates["fulltext_status"] not in _LITERATURE_FULLTEXT_STATUSES:
        raise ValueError("不支持的全文索引状态。")
    updates["updated_at"] = _now()
    assignments = ", ".join(f"{key} = ?" for key in updates)
    def _op() -> dict[str, Any] | None:
        with get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            conn.execute(
                f"UPDATE project_papers SET {assignments} WHERE project_id = ? AND id = ?",
                (*updates.values(), project_id, paper_id),
            )
            paper = _literature_paper_dict(conn.execute(
                "SELECT * FROM project_papers WHERE project_id = ? AND id = ?", (project_id, paper_id)
            ).fetchone())
            if paper:
                _attach_fulltext_pages(conn, [paper])
            return paper

    return run_with_busy_retry(_op)


def delete_project_paper(project_id: str, paper_id: str) -> bool:
    def _op() -> bool:
        with get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            exists = conn.execute(
                "SELECT 1 FROM project_papers WHERE project_id = ? AND id = ?", (project_id, paper_id)
            ).fetchone()
            if not exists:
                return False
            _ensure_literature_fts(conn)
            conn.execute("DELETE FROM paper_chunks_fts WHERE project_id = ? AND paper_id = ?", (project_id, paper_id))
            conn.execute("DELETE FROM paper_chunks WHERE project_id = ? AND paper_id = ?", (project_id, paper_id))
            conn.execute("DELETE FROM project_papers WHERE project_id = ? AND id = ?", (project_id, paper_id))
            return True

    return run_with_busy_retry(_op)


def replace_paper_chunks(project_id: str, paper_id: str, chunks: list[dict[str, Any]]) -> list[dict[str, Any]]:
    def _op() -> list[dict[str, Any]]:
        with get_conn() as conn:
            conn.execute("BEGIN IMMEDIATE")
            paper = conn.execute(
                "SELECT 1 FROM project_papers WHERE project_id = ? AND id = ?", (project_id, paper_id)
            ).fetchone()
            if not paper:
                raise ValueError("找不到该项目文献。")
            _ensure_literature_fts(conn)
            conn.execute("DELETE FROM paper_chunks_fts WHERE project_id = ? AND paper_id = ?", (project_id, paper_id))
            conn.execute("DELETE FROM paper_chunks WHERE project_id = ? AND paper_id = ?", (project_id, paper_id))
            inserted: list[dict[str, Any]] = []
            for chunk in chunks:
                text = str(chunk.get("text") or "").strip()
                if not text:
                    continue
                source_scope = str(chunk.get("source_scope") or "fulltext")
                if source_scope not in {"fulltext", "abstract"}:
                    source_scope = "fulltext"
                chunk_id = str(chunk.get("id") or uuid.uuid4().hex[:16])
                item = {
                    "id": chunk_id,
                    "paper_id": paper_id,
                    "project_id": project_id,
                    "page_number": int(chunk.get("page_number") or 0),
                    "chunk_index": int(chunk.get("chunk_index") or 0),
                    "section": str(chunk.get("section") or "")[:120],
                    "source_scope": source_scope,
                    "text": text,
                    "char_start": int(chunk.get("char_start") or 0),
                    "char_end": int(chunk.get("char_end") or len(text)),
                    "created_at": _now(),
                }
                conn.execute(
                    """
                    INSERT INTO paper_chunks
                    (id, paper_id, project_id, page_number, chunk_index, section, source_scope, text, char_start, char_end, created_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    tuple(item.values()),
                )
                conn.execute(
                    """
                    INSERT INTO paper_chunks_fts
                    (text, chunk_id, paper_id, project_id, page_number, section, source_scope)
                    VALUES (?, ?, ?, ?, ?, ?, ?)
                    """,
                    (item["text"], item["id"], item["paper_id"], item["project_id"], item["page_number"], item["section"], item["source_scope"]),
                )
                inserted.append(item)
            page_count = len({item["page_number"] for item in inserted if item["source_scope"] == "fulltext" and item["page_number"] > 0})
            conn.execute(
                "UPDATE project_papers SET page_count = ?, chunk_count = ?, fulltext_status = ?, updated_at = ? WHERE id = ? AND project_id = ?",
                (page_count, len(inserted), "indexed" if any(item["source_scope"] == "fulltext" for item in inserted) else "abstract_only", _now(), paper_id, project_id),
            )
            return inserted

    return run_with_busy_retry(_op)


def list_paper_chunks(project_id: str, paper_id: str, source_scope: str | None = None) -> list[dict[str, Any]]:
    with get_conn() as conn:
        if source_scope:
            rows = conn.execute(
                "SELECT * FROM paper_chunks WHERE project_id = ? AND paper_id = ? AND source_scope = ? ORDER BY page_number, chunk_index",
                (project_id, paper_id, source_scope),
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT * FROM paper_chunks WHERE project_id = ? AND paper_id = ? ORDER BY page_number, chunk_index",
                (project_id, paper_id),
            ).fetchall()
        return [_chunk_dict(row) for row in rows]


def search_paper_chunks(project_id: str, query: str, limit: int = 20, paper_ids: list[str] | None = None) -> list[dict[str, Any]]:
    clean_query = " ".join(str(query or "").split())
    if not clean_query:
        return []
    lowered_query = clean_query.casefold()
    latin_tokens = list(dict.fromkeys(re.findall(r"[a-z0-9_]+", lowered_query)))
    cjk_runs = _cjk_runs(lowered_query)
    has_cjk = _contains_cjk(clean_query)
    if not latin_tokens and not cjk_runs:
        return []
    safe_limit = max(1, min(100, int(limit)))
    with get_conn() as conn:
        is_virtual = _ensure_literature_fts(conn)
        fts_hits: dict[str, dict[str, Any]] = {}
        fts_terms = latin_tokens + cjk_runs
        if is_virtual and fts_terms:
            fts_query = " OR ".join(f'"{token.replace(chr(34), "")}"' for token in fts_terms if token.replace('"', ""))
            if fts_query:
                filters = ["project_id = ?"]
                params: list[Any] = [fts_query, project_id]
                if paper_ids:
                    filters.append("paper_id IN (" + ",".join("?" for _ in paper_ids) + ")")
                    params.extend(paper_ids)
                try:
                    rows = conn.execute(
                        "SELECT text, chunk_id, paper_id, project_id, page_number, section, source_scope, bm25(paper_chunks_fts) AS rank "
                        "FROM paper_chunks_fts WHERE paper_chunks_fts MATCH ? AND " + " AND ".join(filters) + " "
                        "ORDER BY rank LIMIT ?",
                        (*params, max(safe_limit * 2, 40)),
                    ).fetchall()
                    for row in rows:
                        cid = str(row["chunk_id"])
                        fts_hits[cid] = {
                            "id": cid,
                            "text": row["text"],
                            "paper_id": row["paper_id"],
                            "project_id": row["project_id"],
                            "page_number": int(row["page_number"] or 0),
                            "section": row["section"],
                            "source_scope": row["source_scope"],
                            "score": max(0.1, -float(row["rank"] or 0.0)),
                        }
                except sqlite3.OperationalError:
                    pass

        # When the query contains CJK characters or FTS5 returned 0 hits (unicode61 does not segment CJK),
        # run/fuse Python CJK bigram + substring + BM25 scoring across project chunks.
        py_hits: dict[str, dict[str, Any]] = {}
        if has_cjk or not fts_hits or not is_virtual:
            filters = ["project_id = ?"]
            params = [project_id]
            if paper_ids:
                filters.append("paper_id IN (" + ",".join("?" for _ in paper_ids) + ")")
                params.extend(paper_ids)
            rows = conn.execute("SELECT * FROM paper_chunks WHERE " + " AND ".join(filters), params).fetchall()
            if rows:
                cjk_phrases = [run for run in cjk_runs if len(run) >= 2]
                q_bigrams = list(dict.fromkeys(_cjk_bigrams(lowered_query)))
                q_terms = list(dict.fromkeys([*latin_tokens, *q_bigrams]))
                q_cjk_chars = list(dict.fromkeys(re.findall(r"[\u3400-\u9fff\uf900-\ufaff]", lowered_query)))
                n_docs = len(rows)
                doc_term_freqs: list[dict[str, int]] = []
                doc_lengths: list[int] = []
                df: dict[str, int] = {}
                q_term_set = set(q_terms)
                for row in rows:
                    terms = _literature_search_terms(row["text"])
                    doc_lengths.append(max(1, len(terms)))
                    tf_map: dict[str, int] = {}
                    for term in terms:
                        if term in q_term_set:
                            tf_map[term] = tf_map.get(term, 0) + 1
                    for term in tf_map:
                        df[term] = df.get(term, 0) + 1
                    doc_term_freqs.append(tf_map)
                avgdl = sum(doc_lengths) / max(1, n_docs)
                k1, b = 1.5, 0.75

                for row, tf_map, doc_len in zip(rows, doc_term_freqs, doc_lengths):
                    text_lower = str(row["text"] or "").casefold()
                    bm25_score = 0.0
                    for term, tf in tf_map.items():
                        doc_freq = df.get(term, 0)
                        idf = math.log(((n_docs - doc_freq + 0.5) / (doc_freq + 0.5)) + 1.0)
                        bm25_score += idf * (tf * (k1 + 1.0)) / (tf + k1 * (1.0 - b + b * doc_len / max(1.0, avgdl)))

                    phrase_boost = 0.0
                    if len(lowered_query) >= 2 and lowered_query in text_lower:
                        phrase_boost += 6.0
                    for phrase in cjk_phrases:
                        cnt = text_lower.count(phrase)
                        if cnt > 0:
                            phrase_boost += 4.0 * (1.0 + math.log1p(cnt))

                    total_score = bm25_score + phrase_boost
                    if total_score > 0.0:
                        item = _chunk_dict(row)
                        if item is not None:
                            item["score"] = round(float(total_score), 6)
                            py_hits[str(item["id"])] = item

                # Single-character CJK fallback only when no phrase/bigram/latin match was found
                if not py_hits and not fts_hits and q_cjk_chars:
                    q_char_set = set(q_cjk_chars)
                    for row in rows:
                        text_chars = set(re.findall(r"[\u3400-\u9fff\uf900-\ufaff]", str(row["text"] or "")))
                        overlap = len(q_char_set & text_chars)
                        if overlap:
                            item = _chunk_dict(row)
                            if item is not None:
                                item["score"] = round(overlap / max(1, len(q_char_set)), 6)
                                py_hits[str(item["id"])] = item

        if not py_hits:
            fused = list(fts_hits.values())
        elif not fts_hits:
            fused = list(py_hits.values())
        else:
            merged: dict[str, dict[str, Any]] = {}
            for cid, item in fts_hits.items():
                merged[cid] = dict(item)
            for cid, item in py_hits.items():
                if cid in merged:
                    merged[cid]["score"] = round(float(merged[cid]["score"]) + float(item["score"]), 6)
                else:
                    merged[cid] = dict(item)
            fused = list(merged.values())

        fused.sort(
            key=lambda item: (
                float(item.get("score") or 0.0),
                1 if item.get("source_scope") == "fulltext" else 0,
                -int(item.get("page_number") or 0),
            ),
            reverse=True,
        )
        return fused[:safe_limit]


def save_literature_matrix(project_id: str, title: str, columns: list[Any], rows: list[Any], verification_summary: dict[str, Any], extraction_mode: str) -> dict[str, Any]:
    matrix_id = uuid.uuid4().hex[:16]
    with get_conn() as conn:
        conn.execute(
            "INSERT INTO literature_matrices (id, project_id, title, columns_json, rows_json, verification_summary_json, extraction_mode, created_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (matrix_id, project_id, str(title or "文献对比矩阵")[:300], json.dumps(columns or [], ensure_ascii=False), json.dumps(rows or [], ensure_ascii=False), json.dumps(verification_summary or {}, ensure_ascii=False), str(extraction_mode or "requires_model"), _now()),
        )
        return _matrix_dict(conn.execute("SELECT * FROM literature_matrices WHERE id = ?", (matrix_id,)).fetchone())


def list_literature_matrices(project_id: str, limit: int = 50) -> list[dict[str, Any]]:
    with get_conn() as conn:
        rows = conn.execute(
            "SELECT * FROM literature_matrices WHERE project_id = ? ORDER BY created_at DESC LIMIT ?",
            (project_id, max(1, min(200, int(limit)))),
        ).fetchall()
        return [_matrix_dict(row) for row in rows]


# ---- Round 3: Falsifiable Hypotheses & Precedent Checks ----

_HYPOTHESIS_STATUSES = {
    "draft",
    "verified",
    "selected",
    "shortlisted",
    "reviewing",
    "approved",
    "testing",
    "promoted",
    "validated",
    "falsified",
    "inconclusive",
    "rejected",
    "archived",
}


def _json_nullable_object(value: Any) -> str:
    if value is None:
        return "null"
    if isinstance(value, str):
        stripped = value.strip()
        if not stripped or stripped.lower() == "null":
            return "null"
        try:
            parsed = json.loads(stripped)
        except (TypeError, ValueError):
            return "null"
        return json.dumps(parsed, ensure_ascii=False) if isinstance(parsed, dict) else "null"
    if isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False)
    return "null"


def _hypothesis_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if not row:
        return None
    item = dict(row)
    anchors = _decode_json(item.pop("evidence_anchors_json", "[]") or "[]", [])
    item["evidence_anchors"] = anchors if isinstance(anchors, list) else []
    precedent_check = _decode_json(item.pop("precedent_check_json", "null") or "null", None)
    item["precedent_check"] = precedent_check if isinstance(precedent_check, dict) else None
    feasibility = _decode_json(item.pop("feasibility_json", "{}") or "{}", {})
    item["feasibility"] = feasibility if isinstance(feasibility, dict) else {}
    falsification = _decode_json(item.pop("falsification_test_json", "{}") or "{}", {})
    item["falsification_test"] = falsification if isinstance(falsification, dict) else {}
    review_history = _decode_json(item.pop("review_history_json", "[]") or "[]", [])
    item["review_history"] = review_history if isinstance(review_history, list) else []
    item["pairwise_wins"] = max(0, int(item.get("pairwise_wins") or 0))
    item["pairwise_losses"] = max(0, int(item.get("pairwise_losses") or 0))
    return item


def _precedent_check_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if not row:
        return None
    item = dict(row)
    queries = _decode_json(item.pop("queries_json", "[]") or "[]", [])
    queries_list = queries if isinstance(queries, list) else []
    item["queries"] = queries_list
    item["queries_used"] = list(queries_list)
    precedents = _decode_json(item.pop("precedents_json", "[]") or "[]", [])
    item["precedents"] = precedents if isinstance(precedents, list) else []
    raw_summary = _decode_json(item.pop("summary_json", "{}") or "{}", {})
    if isinstance(raw_summary, str):
        summary_meta: dict[str, Any] = {"text": raw_summary}
    elif isinstance(raw_summary, dict):
        summary_meta = dict(raw_summary)
    else:
        summary_meta = {}
    item["summary"] = str(summary_meta.get("text") or "").strip()
    item["summary_meta"] = summary_meta
    item["differentiation_advice"] = str(summary_meta.get("differentiation_advice") or "").strip()
    sources_checked = summary_meta.get("sources_checked")
    item["sources_checked"] = sources_checked if isinstance(sources_checked, list) else []
    local_only = bool(summary_meta.get("local_only") or summary_meta.get("privacy_blocked"))
    item["local_only"] = local_only
    item["privacy_blocked"] = local_only
    warnings = summary_meta.get("warnings")
    item["warnings"] = warnings if isinstance(warnings, list) else []
    errors = summary_meta.get("errors")
    item["errors"] = errors if isinstance(errors, (dict, list)) else {}
    decomposed_facets = summary_meta.get("decomposed_facets")
    item["decomposed_facets"] = decomposed_facets if isinstance(decomposed_facets, (dict, list)) else {}
    item["confidence"] = summary_meta.get("confidence")
    return item


def create_research_hypothesis(
    project_id: str,
    data: dict[str, Any] | None = None,
    **fields: Any,
) -> dict[str, Any]:
    payload = {**(data or {}), **fields}
    statement = str(payload.get("hypothesis_statement") or "").strip()[:4000]
    if not statement:
        raise ValueError("假说陈述 hypothesis_statement 不能为空。")
    title = str(payload.get("title") or "").strip()[:300] or statement[:80]
    status = str(payload.get("status") or "draft").strip() or "draft"
    if status not in _HYPOTHESIS_STATUSES:
        raise ValueError(f"不支持的假说状态：{status}")
    hid = str(payload.get("id") or f"hyp_{uuid.uuid4().hex[:12]}").strip()
    now = _now()
    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO research_hypotheses
            (id, project_id, title, gap_summary, hypothesis_statement, mechanism_rationale,
             evidence_anchors_json, novelty_verdict, precedent_check_json, feasibility_json,
             falsification_test_json, review_history_json, pairwise_wins, pairwise_losses,
             status, source_mode, created_at, updated_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                hid,
                project_id,
                title,
                str(payload.get("gap_summary") or "").strip()[:3000],
                statement,
                str(payload.get("mechanism_rationale") or "").strip()[:4000],
                _json_list(payload.get("evidence_anchors", payload.get("evidence_anchors_json", []))),
                str(payload.get("novelty_verdict") or "unchecked").strip()[:64] or "unchecked",
                _json_nullable_object(payload.get("precedent_check", payload.get("precedent_check_json"))),
                _json_object(payload.get("feasibility", payload.get("feasibility_json", {}))),
                _json_object(payload.get("falsification_test", payload.get("falsification_test_json", {}))),
                _json_list(payload.get("review_history", payload.get("review_history_json", []))),
                max(0, int(payload.get("pairwise_wins") or 0)),
                max(0, int(payload.get("pairwise_losses") or 0)),
                status,
                str(payload.get("source_mode") or "llm_library_grounded").strip()[:80] or "llm_library_grounded",
                now,
                now,
            ),
        )
        row = conn.execute(
            "SELECT * FROM research_hypotheses WHERE project_id = ? AND id = ?",
            (project_id, hid),
        ).fetchone()
        return _hypothesis_dict(row)  # type: ignore[return-value]


def get_research_hypothesis(project_id: str, hypothesis_id: str | None = None) -> dict[str, Any] | None:
    with get_conn() as conn:
        if hypothesis_id is None:
            row = conn.execute(
                "SELECT * FROM research_hypotheses WHERE id = ?",
                (project_id,),
            ).fetchone()
        else:
            row = conn.execute(
                "SELECT * FROM research_hypotheses WHERE project_id = ? AND id = ?",
                (project_id, hypothesis_id),
            ).fetchone()
        return _hypothesis_dict(row)


def list_research_hypotheses(
    project_id: str,
    *,
    status: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    safe_limit = max(1, min(500, int(limit)))
    with get_conn() as conn:
        if status and status != "all":
            rows = conn.execute(
                """
                SELECT * FROM research_hypotheses
                WHERE project_id = ? AND status = ?
                ORDER BY updated_at DESC, created_at DESC LIMIT ?
                """,
                (project_id, status, safe_limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT * FROM research_hypotheses
                WHERE project_id = ?
                ORDER BY updated_at DESC, created_at DESC LIMIT ?
                """,
                (project_id, safe_limit),
            ).fetchall()
        return [_hypothesis_dict(row) for row in rows if row is not None]


def update_research_hypothesis(
    project_id: str,
    hypothesis_id: str,
    **fields: Any,
) -> dict[str, Any] | None:
    allowed = {
        "title",
        "gap_summary",
        "hypothesis_statement",
        "mechanism_rationale",
        "evidence_anchors",
        "novelty_verdict",
        "precedent_check",
        "feasibility",
        "falsification_test",
        "review_history",
        "pairwise_wins",
        "pairwise_losses",
        "status",
        "source_mode",
    }
    updates: list[str] = []
    params: list[Any] = []
    for key, val in fields.items():
        if key not in allowed:
            continue
        if key == "status":
            cleaned_status = str(val or "").strip()
            if cleaned_status not in _HYPOTHESIS_STATUSES:
                raise ValueError(f"不支持的假说状态：{cleaned_status}")
            updates.append("status = ?")
            params.append(cleaned_status)
        elif key == "title":
            cleaned_title = str(val or "").strip()[:300]
            if not cleaned_title:
                raise ValueError("假说标题不能为空。")
            updates.append("title = ?")
            params.append(cleaned_title)
        elif key == "hypothesis_statement":
            cleaned_stmt = str(val or "").strip()[:4000]
            if not cleaned_stmt:
                raise ValueError("假说陈述不能为空。")
            updates.append("hypothesis_statement = ?")
            params.append(cleaned_stmt)
        elif key == "gap_summary":
            updates.append("gap_summary = ?")
            params.append(str(val or "").strip()[:3000])
        elif key == "mechanism_rationale":
            updates.append("mechanism_rationale = ?")
            params.append(str(val or "").strip()[:4000])
        elif key == "novelty_verdict":
            updates.append("novelty_verdict = ?")
            params.append(str(val or "unchecked").strip()[:64] or "unchecked")
        elif key == "source_mode":
            updates.append("source_mode = ?")
            params.append(str(val or "llm_library_grounded").strip()[:80] or "llm_library_grounded")
        elif key == "evidence_anchors":
            updates.append("evidence_anchors_json = ?")
            params.append(_json_list(val))
        elif key == "precedent_check":
            updates.append("precedent_check_json = ?")
            params.append(_json_nullable_object(val))
        elif key == "feasibility":
            updates.append("feasibility_json = ?")
            params.append(_json_object(val))
        elif key == "falsification_test":
            updates.append("falsification_test_json = ?")
            params.append(_json_object(val))
        elif key == "review_history":
            updates.append("review_history_json = ?")
            params.append(_json_list(val))
        elif key in {"pairwise_wins", "pairwise_losses"}:
            updates.append(f"{key} = ?")
            params.append(max(0, int(val or 0)))
    if not updates:
        return get_research_hypothesis(project_id, hypothesis_id)
    updates.append("updated_at = ?")
    params.append(_now())
    params.extend([project_id, hypothesis_id])
    with get_conn() as conn:
        cur = conn.execute(
            f"UPDATE research_hypotheses SET {', '.join(updates)} WHERE project_id = ? AND id = ?",
            params,
        )
        if cur.rowcount == 0:
            return None
        row = conn.execute(
            "SELECT * FROM research_hypotheses WHERE project_id = ? AND id = ?",
            (project_id, hypothesis_id),
        ).fetchone()
        return _hypothesis_dict(row)


def delete_research_hypothesis(project_id: str, hypothesis_id: str) -> bool:
    with get_conn() as conn:
        cur = conn.execute(
            "DELETE FROM research_hypotheses WHERE project_id = ? AND id = ?",
            (project_id, hypothesis_id),
        )
        return cur.rowcount > 0


def save_precedent_check(
    project_id: str,
    data: dict[str, Any] | None = None,
    **fields: Any,
) -> dict[str, Any]:
    payload = {**(data or {}), **fields}
    idea_text = str(payload.get("idea_text") or "").strip()[:6000]
    if not idea_text:
        raise ValueError("反查新内容 idea_text 不能为空。")
    cid = str(payload.get("id") or f"pc_{uuid.uuid4().hex[:12]}").strip()
    now = _now()

    raw_queries = payload.get("queries_used")
    if raw_queries is None:
        raw_queries = payload.get("queries", payload.get("queries_json", []))

    raw_summary = payload.get("summary", payload.get("summary_json", {}))
    summary_envelope: dict[str, Any] = {}
    if isinstance(payload.get("summary_meta"), dict):
        summary_envelope.update(payload["summary_meta"])
    if isinstance(raw_summary, dict):
        summary_envelope.update(raw_summary)
    elif isinstance(raw_summary, str):
        trimmed_summary = raw_summary.strip()
        if trimmed_summary.startswith("{"):
            try:
                parsed_sum = json.loads(trimmed_summary)
                if isinstance(parsed_sum, dict):
                    summary_envelope.update(parsed_sum)
                else:
                    summary_envelope["text"] = trimmed_summary
            except (TypeError, ValueError):
                summary_envelope["text"] = trimmed_summary
        else:
            summary_envelope["text"] = trimmed_summary

    if "differentiation_advice" in payload and payload["differentiation_advice"] is not None:
        summary_envelope["differentiation_advice"] = str(payload["differentiation_advice"]).strip()
    if "sources_checked" in payload and isinstance(payload["sources_checked"], list):
        summary_envelope["sources_checked"] = payload["sources_checked"]
    if "local_only" in payload or "privacy_blocked" in payload:
        is_local = bool(payload.get("local_only") or payload.get("privacy_blocked"))
        summary_envelope["local_only"] = is_local
        summary_envelope["privacy_blocked"] = is_local
    if "warnings" in payload and isinstance(payload["warnings"], list):
        summary_envelope["warnings"] = payload["warnings"]
    if "errors" in payload and isinstance(payload["errors"], (dict, list)):
        summary_envelope["errors"] = payload["errors"]
    if "decomposed_facets" in payload and isinstance(payload["decomposed_facets"], (dict, list)):
        summary_envelope["decomposed_facets"] = payload["decomposed_facets"]
    if "confidence" in payload:
        summary_envelope["confidence"] = payload["confidence"]
    if "total_checked" not in summary_envelope:
        raw_precs = payload.get("precedents", payload.get("precedents_json", []))
        summary_envelope["total_checked"] = len(raw_precs) if isinstance(raw_precs, list) else 0

    with get_conn() as conn:
        conn.execute(
            """
            INSERT INTO precedent_checks
            (id, project_id, hypothesis_id, idea_text, title, novelty_verdict, verdict_label,
             queries_json, precedents_json, summary_json, mode, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                cid,
                project_id,
                str(payload.get("hypothesis_id") or "").strip()[:80],
                idea_text,
                str(payload.get("title") or "").strip()[:300],
                str(payload.get("novelty_verdict") or "unchecked").strip()[:64] or "unchecked",
                str(payload.get("verdict_label") or "").strip()[:200],
                _json_list(raw_queries),
                _json_list(payload.get("precedents", payload.get("precedents_json", []))),
                _json_object(summary_envelope),
                str(payload.get("mode") or "deterministic_retrieval").strip()[:80] or "deterministic_retrieval",
                now,
            ),
        )
        row = conn.execute(
            "SELECT * FROM precedent_checks WHERE project_id = ? AND id = ?",
            (project_id, cid),
        ).fetchone()
        return _precedent_check_dict(row)  # type: ignore[return-value]


def list_precedent_checks(
    project_id: str,
    *,
    hypothesis_id: str | None = None,
    limit: int = 50,
) -> list[dict[str, Any]]:
    safe_limit = max(1, min(200, int(limit)))
    with get_conn() as conn:
        if hypothesis_id:
            rows = conn.execute(
                """
                SELECT * FROM precedent_checks
                WHERE project_id = ? AND hypothesis_id = ?
                ORDER BY created_at DESC LIMIT ?
                """,
                (project_id, hypothesis_id, safe_limit),
            ).fetchall()
        else:
            rows = conn.execute(
                """
                SELECT * FROM precedent_checks
                WHERE project_id = ?
                ORDER BY created_at DESC LIMIT ?
                """,
                (project_id, safe_limit),
            ).fetchall()
        return [_precedent_check_dict(row) for row in rows if row is not None]
