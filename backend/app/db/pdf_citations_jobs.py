"""Round 8 SQLite schema migrations and persistence helpers (implicit namespace package app.db).

Provides idempotent schema upgrades and atomic transaction helpers for:
- ``paper_chunks.bbox_json`` and ``paper_page_layouts`` (PDF block coordinates)
- ``project_papers`` bibliographic & PRISMA 2020 screening columns + concurrency-safe dedup upsert
- ``usage_logs`` telemetry columns/indexes and ``llm_budgets`` soft/hard caps
- ``background_jobs`` persistent job queue (no automatic replay of LLM jobs)
"""
from __future__ import annotations

from contextlib import contextmanager
import json
import re
import sqlite3
import time
import uuid
from typing import Any, Iterator

from .. import storage

SCREENING_STAGES = ("identification", "screening", "eligibility", "included", "excluded")
_SCREENING_STAGE_SET = set(SCREENING_STAGES)
BUDGET_PERIODS = ("daily", "weekly", "monthly", "total")
_BUDGET_PERIOD_SET = set(BUDGET_PERIODS)
JOB_STATUSES = ("pending", "running", "interrupted", "done", "failed", "cancelled")
_JOB_STATUS_SET = set(JOB_STATUSES)
_JOB_STATUS_ALIASES = {"queued": "pending", "completed": "done"}
_TERMINAL_JOB_STATUSES = {"interrupted", "done", "failed", "cancelled"}


@contextmanager
def immediate_tx(*, max_retries: int = 8) -> Iterator[sqlite3.Connection]:
    """Run a SQLite BEGIN IMMEDIATE transaction with exponential backoff on SQLITE_BUSY."""
    attempt = 0
    while True:
        try:
            with storage.get_conn() as conn:
                conn.execute("BEGIN IMMEDIATE")
                try:
                    yield conn
                    return
                except BaseException:
                    try:
                        conn.rollback()
                    except sqlite3.Error:
                        pass
                    raise
        except sqlite3.OperationalError as exc:
            msg = str(exc).lower()
            if ("locked" in msg or "busy" in msg) and attempt < max_retries:
                attempt += 1
                time.sleep(min(0.25, 0.015 * (2 ** (attempt - 1))))
                continue
            raise


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str]:
    if not _table_exists(conn, table_name):
        return set()
    rows = conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    return {str(r["name"]) for r in rows}


def _add_column_if_missing(
    conn: sqlite3.Connection,
    table_name: str,
    col_name: str,
    col_def: str,
    existing_cols: set[str] | None = None,
) -> None:
    cols = existing_cols if existing_cols is not None else _table_columns(conn, table_name)
    if col_name not in cols:
        conn.execute(f"ALTER TABLE {table_name} ADD COLUMN {col_name} {col_def}")
        cols.add(col_name)


def ensure_r8_schema(conn: sqlite3.Connection | None = None) -> None:
    """Idempotently migrate Round 8 columns, indexes, and tables on the active SQLite DB."""
    if conn is None:
        with storage.get_conn() as owned_conn:
            ensure_r8_schema(owned_conn)
        return

    if _table_exists(conn, "paper_chunks"):
        chunk_cols = _table_columns(conn, "paper_chunks")
        _add_column_if_missing(conn, "paper_chunks", "bbox_json", "TEXT NOT NULL DEFAULT '[]'", chunk_cols)

    if _table_exists(conn, "project_papers"):
        paper_cols = _table_columns(conn, "project_papers")
        _add_column_if_missing(conn, "project_papers", "entry_type", "TEXT NOT NULL DEFAULT ''", paper_cols)
        _add_column_if_missing(conn, "project_papers", "volume", "TEXT NOT NULL DEFAULT ''", paper_cols)
        _add_column_if_missing(conn, "project_papers", "issue", "TEXT NOT NULL DEFAULT ''", paper_cols)
        _add_column_if_missing(conn, "project_papers", "pages", "TEXT NOT NULL DEFAULT ''", paper_cols)
        _add_column_if_missing(
            conn, "project_papers", "screening_stage", "TEXT NOT NULL DEFAULT 'included'", paper_cols
        )
        _add_column_if_missing(conn, "project_papers", "exclude_reason", "TEXT NOT NULL DEFAULT ''", paper_cols)

    if _table_exists(conn, "usage_logs"):
        usage_cols = _table_columns(conn, "usage_logs")
        _add_column_if_missing(conn, "usage_logs", "cached_tokens", "INTEGER NOT NULL DEFAULT 0", usage_cols)
        _add_column_if_missing(conn, "usage_logs", "reasoning_tokens", "INTEGER NOT NULL DEFAULT 0", usage_cols)
        _add_column_if_missing(conn, "usage_logs", "usage_estimated", "INTEGER NOT NULL DEFAULT 0", usage_cols)
        _add_column_if_missing(conn, "usage_logs", "job_id", "TEXT NOT NULL DEFAULT ''", usage_cols)
        _add_column_if_missing(conn, "usage_logs", "budget_gate", "TEXT NOT NULL DEFAULT ''", usage_cols)
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_usage_logs_conv_created ON usage_logs(conversation_id, created_at)"
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS idx_usage_logs_proj_created ON usage_logs(project_id, created_at)"
        )

    for stmt in (
        """
        CREATE TABLE IF NOT EXISTS paper_page_layouts (
            project_id TEXT NOT NULL,
            paper_id TEXT NOT NULL REFERENCES project_papers(id) ON DELETE CASCADE,
            page_number INTEGER NOT NULL,
            page_width REAL NOT NULL DEFAULT 612.0,
            page_height REAL NOT NULL DEFAULT 792.0,
            is_two_column INTEGER NOT NULL DEFAULT 0,
            coordinate_mode TEXT NOT NULL DEFAULT 'text_only',
            blocks_json TEXT NOT NULL DEFAULT '[]',
            updated_at REAL NOT NULL,
            PRIMARY KEY (project_id, paper_id, page_number)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS llm_budgets (
            project_id TEXT NOT NULL,
            period TEXT NOT NULL DEFAULT 'monthly',
            soft_usd REAL NOT NULL DEFAULT 0.0,
            hard_usd REAL NOT NULL DEFAULT 0.0,
            updated_at REAL NOT NULL,
            PRIMARY KEY (project_id, period)
        )
        """,
        """
        CREATE TABLE IF NOT EXISTS background_jobs (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL DEFAULT 'default',
            conversation_id TEXT NOT NULL DEFAULT '',
            job_type TEXT NOT NULL DEFAULT 'generic',
            title TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'pending',
            progress REAL NOT NULL DEFAULT 0.0,
            message TEXT NOT NULL DEFAULT '',
            payload_json TEXT NOT NULL DEFAULT '{}',
            result_json TEXT NOT NULL DEFAULT '{}',
            error TEXT NOT NULL DEFAULT '',
            cancel_requested INTEGER NOT NULL DEFAULT 0,
            may_incur_llm_cost INTEGER NOT NULL DEFAULT 0,
            created_at REAL NOT NULL,
            started_at REAL NOT NULL DEFAULT 0,
            updated_at REAL NOT NULL,
            finished_at REAL NOT NULL DEFAULT 0
        )
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_background_jobs_status
            ON background_jobs(status, created_at DESC)
        """,
        """
        CREATE INDEX IF NOT EXISTS idx_background_jobs_project
            ON background_jobs(project_id, created_at DESC)
        """,
    ):
        conn.execute(stmt)


def _decode_json(raw: Any, fallback: Any) -> Any:
    if isinstance(raw, (list, dict)):
        return raw
    try:
        return json.loads(str(raw or ""))
    except (TypeError, ValueError):
        return fallback


def _norm_doi(value: Any) -> str:
    raw = str(value or "").strip()
    cleaned = re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*|urn:doi:)", "", raw, flags=re.I)
    return cleaned.rstrip(".,;)]").strip().casefold()


def _norm_arxiv_base(value: Any) -> str:
    raw = str(value or "").strip()
    if not raw:
        return ""
    m = re.search(r"(\d{4}\.\d{4,5})(?:v\d+)?", raw, flags=re.I)
    if m:
        return m.group(1).casefold()
    m_old = re.search(r"([a-z\-]+/\d{7})(?:v\d+)?", raw, flags=re.I)
    if m_old:
        return m_old.group(1).casefold()
    return raw.casefold()


def _norm_title(value: Any) -> str:
    return re.sub(r"[^\w\u4e00-\u9fff]+", "", str(value or "").casefold())


# ---------------------------------------------------------------------------
# PDF Page Layout & Chunk Bounding Box Persistence
# ---------------------------------------------------------------------------

def save_paper_layout_and_chunk_bboxes(
    project_id: str,
    paper_id: str,
    pages: list[dict[str, Any]],
    stored_chunks: list[dict[str, Any]],
    source_chunks: list[dict[str, Any]],
) -> None:
    """Persist page layouts and matched block bboxes onto stored paper_chunks."""
    now = time.time()
    bbox_by_id: dict[str, str] = {}
    for src in source_chunks:
        cid = str(src.get("id") or "")
        if not cid:
            continue
        raw_bboxes = src.get("bbox_json")
        if isinstance(raw_bboxes, str):
            bbox_by_id[cid] = raw_bboxes
        elif isinstance(raw_bboxes, list):
            bbox_by_id[cid] = json.dumps(raw_bboxes, ensure_ascii=False)
        else:
            bbox_by_id[cid] = "[]"

    ensure_r8_schema()
    with immediate_tx() as conn:
        for idx, stored in enumerate(stored_chunks):
            cid = str(stored.get("id") or "")
            if not cid:
                continue
            bbox_str = bbox_by_id.get(cid)
            if bbox_str is None and idx < len(source_chunks):
                raw_b = source_chunks[idx].get("bbox_json")
                bbox_str = raw_b if isinstance(raw_b, str) else json.dumps(raw_b or [], ensure_ascii=False)
            if bbox_str is not None:
                conn.execute(
                    "UPDATE paper_chunks SET bbox_json = ? WHERE id = ? AND project_id = ?",
                    (bbox_str, cid, project_id),
                )

        conn.execute(
            "DELETE FROM paper_page_layouts WHERE project_id = ? AND paper_id = ?",
            (project_id, paper_id),
        )
        for pg in pages:
            page_num = int(pg.get("page_number") or 0)
            if page_num <= 0:
                continue
            blocks = pg.get("blocks") if isinstance(pg.get("blocks"), list) else []
            coord_mode = str(pg.get("coordinate_mode") or ("pdf_blocks" if blocks else "text_only"))
            if not blocks:
                coord_mode = "text_only"
            pw = float(pg.get("page_width") or 612.0)
            ph = float(pg.get("page_height") or 792.0)
            conn.execute(
                """
                INSERT INTO paper_page_layouts
                (project_id, paper_id, page_number, page_width, page_height, is_two_column,
                 coordinate_mode, blocks_json, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    project_id,
                    paper_id,
                    page_num,
                    pw,
                    ph,
                    1 if pg.get("is_two_column") else 0,
                    coord_mode,
                    json.dumps(blocks, ensure_ascii=False),
                    now,
                ),
            )


def get_paper_page_layout(project_id: str, paper_id: str, page_number: int) -> dict[str, Any] | None:
    """Fetch stored layout and normalized blocks for one PDF page, or reconstruct from chunks."""
    with storage.get_conn() as conn:
        ensure_r8_schema(conn)
        paper = conn.execute(
            "SELECT page_count FROM project_papers WHERE project_id = ? AND id = ?",
            (project_id, paper_id),
        ).fetchone()
        if not paper:
            return None
        page_count = int(paper["page_count"] or 0)
        row = conn.execute(
            """
            SELECT * FROM paper_page_layouts
            WHERE project_id = ? AND paper_id = ? AND page_number = ?
            """,
            (project_id, paper_id, int(page_number)),
        ).fetchone()
        if row:
            blocks = _decode_json(row["blocks_json"], [])
            if not isinstance(blocks, list):
                blocks = []
            mode = str(row["coordinate_mode"] or ("pdf_blocks" if blocks else "text_only"))
            if not blocks:
                mode = "text_only"
            return {
                "paper_id": paper_id,
                "page_number": int(row["page_number"]),
                "page_count": max(page_count, int(row["page_number"])),
                "page_width": float(row["page_width"] or 612.0),
                "page_height": float(row["page_height"] or 792.0),
                "is_two_column": bool(row["is_two_column"]),
                "blocks": blocks,
                "coordinate_mode": mode,
            }

        # Fallback: check paper_chunks.bbox_json for this page if layout table wasn't populated
        chunk_rows = conn.execute(
            """
            SELECT bbox_json FROM paper_chunks
            WHERE project_id = ? AND paper_id = ? AND page_number = ? AND source_scope = 'fulltext'
            ORDER BY chunk_index
            """,
            (project_id, paper_id, int(page_number)),
        ).fetchall()
        merged_blocks: list[dict[str, Any]] = []
        seen_bids: set[str] = set()
        for cr in chunk_rows:
            items = _decode_json(cr["bbox_json"], [])
            if not isinstance(items, list):
                continue
            for blk in items:
                if not isinstance(blk, dict) or not isinstance(blk.get("bbox"), list):
                    continue
                bid = str(blk.get("block_id") or f"b_{len(merged_blocks)}")
                if bid in seen_bids:
                    continue
                seen_bids.add(bid)
                merged_blocks.append(blk)
        if merged_blocks:
            return {
                "paper_id": paper_id,
                "page_number": int(page_number),
                "page_count": page_count,
                "page_width": 612.0,
                "page_height": 792.0,
                "is_two_column": any(b.get("column") in {"left", "right"} for b in merged_blocks),
                "blocks": merged_blocks,
                "coordinate_mode": "pdf_blocks",
            }
        return None


# ---------------------------------------------------------------------------
# Atomic Paper Upsert, Unlimited Listing & PRISMA 2020 Screening
# ---------------------------------------------------------------------------

def _paper_row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if not row:
        return None
    item = dict(row)
    item["authors"] = _decode_json(item.pop("authors_json", "[]"), [])
    item["tags"] = _decode_json(item.pop("tags_json", "[]"), [])
    item.setdefault("entry_type", "")
    item.setdefault("volume", "")
    item.setdefault("issue", "")
    item.setdefault("pages", "")
    item.setdefault("screening_stage", "included")
    item.setdefault("exclude_reason", "")
    return item


def atomic_upsert_project_paper(
    project_id: str,
    paper: dict[str, Any],
    *,
    skip_if_duplicate: bool = False,
) -> tuple[dict[str, Any], str]:
    """Atomically deduplicate (by DOI / arXiv / normalized title) and upsert under BEGIN IMMEDIATE."""
    title = str(paper.get("title") or "").strip()[:1000]
    doi = _norm_doi(paper.get("doi"))
    arxiv_id = str(paper.get("arxiv_id") or "").strip()
    arxiv_base = _norm_arxiv_base(arxiv_id)
    title_key = _norm_title(title)

    source_type = str(paper.get("source_type") or "search").strip()
    if source_type not in {"search", "upload", "zotero", "citation_expand"}:
        source_type = "search"
    status = str(paper.get("fulltext_status") or "none").strip()
    if status not in {"none", "abstract_only", "indexed", "failed"}:
        status = "none"
    screening_stage = str(paper.get("screening_stage") or "included").strip().lower()
    if screening_stage not in _SCREENING_STAGE_SET:
        screening_stage = "included"
    exclude_reason = str(paper.get("exclude_reason") or "").strip()[:500]
    entry_type = str(paper.get("entry_type") or "").strip().lower()[:40]
    volume = str(paper.get("volume") or "").strip()[:60]
    issue = str(paper.get("issue") or "").strip()[:60]
    pages = str(paper.get("pages") or "").strip()[:80]
    now = time.time()

    ensure_r8_schema()
    with immediate_tx() as conn:
        storage._ensure_literature_fts(conn)
        rows = conn.execute(
            "SELECT * FROM project_papers WHERE project_id = ?",
            (project_id,),
        ).fetchall()

        existing = None
        requested_id = str(paper.get("id") or "").strip()
        year_val = int(paper["year"]) if paper.get("year") else None

        for cand in rows:
            if requested_id and cand["id"] == requested_id:
                existing = cand
                break
            if doi and _norm_doi(cand["doi"]) == doi:
                existing = cand
                break
            if arxiv_base and _norm_arxiv_base(cand["arxiv_id"]) == arxiv_base:
                existing = cand
                break
            cand_title = _norm_title(cand["title"])
            if title_key and cand_title == title_key and (
                not year_val or not cand["year"] or int(cand["year"]) == year_val
            ):
                existing = cand
                break

        if existing and skip_if_duplicate:
            existing_dict = _paper_row_to_dict(existing)
            assert existing_dict is not None
            storage._attach_fulltext_pages(conn, [existing_dict])
            return existing_dict, "duplicate"

        paper_id = existing["id"] if existing else (requested_id or uuid.uuid4().hex[:16])
        authors = paper.get("authors", paper.get("authors_json", []))
        if not authors and existing:
            authors = _decode_json(existing["authors_json"], [])
        if not isinstance(authors, list):
            authors = []
        tags = paper.get("tags", paper.get("tags_json", []))
        if not tags and existing:
            tags = _decode_json(existing["tags_json"], [])
        if not isinstance(tags, list):
            tags = []

        authors_json = json.dumps(authors, ensure_ascii=False)
        tags_json = json.dumps(tags, ensure_ascii=False)

        values = {
            "project_id": project_id,
            "title": title or (existing["title"] if existing else "未命名文献"),
            "authors_json": authors_json,
            "year": year_val if year_val is not None else (existing["year"] if existing else None),
            "journal": str(paper.get("journal") or paper.get("venue") or (existing["journal"] if existing else ""))[:500],
            "doi": doi or (existing["doi"] if existing else ""),
            "arxiv_id": arxiv_id.casefold() or (existing["arxiv_id"] if existing else ""),
            "pmid": str(paper.get("pmid") or (existing["pmid"] if existing else "")).strip(),
            "openalex_id": str(paper.get("openalex_id") or (existing["openalex_id"] if existing else "")),
            "abstract": str(paper.get("abstract") or (existing["abstract"] if existing else ""))[:10000],
            "cited_by_count": paper.get(
                "cited_by_count",
                paper.get("citations", existing["cited_by_count"] if existing else None),
            ),
            "oa_pdf_url": str(paper.get("oa_pdf_url") or paper.get("pdf_url") or (existing["oa_pdf_url"] if existing else "")),
            "local_pdf_path": str(paper.get("local_pdf_path") or (existing["local_pdf_path"] if existing else "")),
            "source_type": source_type if (not existing or paper.get("source_type")) else existing["source_type"],
            "fulltext_status": status if paper.get("fulltext_status") else (existing["fulltext_status"] if existing else status),
            "page_count": int(paper.get("page_count") or (existing["page_count"] if existing else 0)),
            "chunk_count": int(paper.get("chunk_count") or (existing["chunk_count"] if existing else 0)),
            "bibtex_key": str(paper.get("bibtex_key") or (existing["bibtex_key"] if existing else "")),
            "tags_json": tags_json,
            "entry_type": entry_type or (existing["entry_type"] if existing else ""),
            "volume": volume or (existing["volume"] if existing else ""),
            "issue": issue or (existing["issue"] if existing else ""),
            "pages": pages or (existing["pages"] if existing else ""),
            "screening_stage": (
                screening_stage
                if (not existing or paper.get("screening_stage"))
                else (existing["screening_stage"] or "included")
            ),
            "exclude_reason": (
                exclude_reason
                if (not existing or "exclude_reason" in paper)
                else (existing["exclude_reason"] or "")
            ),
            "updated_at": now,
        }

        if existing:
            conn.execute(
                """
                UPDATE project_papers SET
                    title=?, authors_json=?, year=?, journal=?, doi=?, arxiv_id=?, pmid=?,
                    openalex_id=?, abstract=?, cited_by_count=?, oa_pdf_url=?, local_pdf_path=?,
                    source_type=?, fulltext_status=?, page_count=?, chunk_count=?, bibtex_key=?,
                    tags_json=?, entry_type=?, volume=?, issue=?, pages=?,
                    screening_stage=?, exclude_reason=?, updated_at=?
                WHERE id=? AND project_id=?
                """,
                (
                    values["title"], values["authors_json"], values["year"], values["journal"],
                    values["doi"], values["arxiv_id"], values["pmid"], values["openalex_id"],
                    values["abstract"], values["cited_by_count"], values["oa_pdf_url"],
                    values["local_pdf_path"], values["source_type"], values["fulltext_status"],
                    values["page_count"], values["chunk_count"], values["bibtex_key"],
                    values["tags_json"], values["entry_type"], values["volume"], values["issue"],
                    values["pages"], values["screening_stage"], values["exclude_reason"],
                    values["updated_at"], paper_id, project_id,
                ),
            )
            action = "updated"
        else:
            conn.execute(
                """
                INSERT INTO project_papers
                (id, project_id, title, authors_json, year, journal, doi, arxiv_id, pmid,
                 openalex_id, abstract, cited_by_count, oa_pdf_url, local_pdf_path, source_type,
                 fulltext_status, page_count, chunk_count, bibtex_key, tags_json,
                 entry_type, volume, issue, pages, screening_stage, exclude_reason,
                 created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    paper_id, values["project_id"], values["title"], values["authors_json"],
                    values["year"], values["journal"], values["doi"], values["arxiv_id"],
                    values["pmid"], values["openalex_id"], values["abstract"],
                    values["cited_by_count"], values["oa_pdf_url"], values["local_pdf_path"],
                    values["source_type"], values["fulltext_status"], values["page_count"],
                    values["chunk_count"], values["bibtex_key"], values["tags_json"],
                    values["entry_type"], values["volume"], values["issue"], values["pages"],
                    values["screening_stage"], values["exclude_reason"], now, values["updated_at"],
                ),
            )
            action = "imported"

        row = conn.execute("SELECT * FROM project_papers WHERE id = ?", (paper_id,)).fetchone()
        paper_dict = _paper_row_to_dict(row)
        assert paper_dict is not None
        storage._attach_fulltext_pages(conn, [paper_dict])
        return paper_dict, action


def list_all_project_papers(
    project_id: str,
    *,
    query: str = "",
    screening_stage: str | None = None,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """List project papers without the legacy 500-row hard cap."""
    with storage.get_conn() as conn:
        ensure_r8_schema(conn)
        clauses = ["project_id = ?"]
        params: list[Any] = [project_id]
        if query and query.strip():
            needle = f"%{query.strip()}%"
            clauses.append("(title LIKE ? OR doi LIKE ? OR abstract LIKE ? OR journal LIKE ?)")
            params.extend([needle, needle, needle, needle])
        if screening_stage is not None and str(screening_stage).strip():
            stage = str(screening_stage).strip().lower()
            if stage not in _SCREENING_STAGE_SET:
                raise ValueError(f"不支持的筛选阶段：{screening_stage}")
            clauses.append("COALESCE(NULLIF(screening_stage, ''), 'included') = ?")
            params.append(stage)

        sql = f"SELECT * FROM project_papers WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC, created_at DESC"
        if limit is not None and int(limit) > 0:
            sql += " LIMIT ?"
            params.append(int(limit))
        rows = conn.execute(sql, params).fetchall()
        papers = [p for p in (_paper_row_to_dict(r) for r in rows) if p is not None]
        return storage._attach_fulltext_pages(conn, papers)


def update_paper_screening(
    project_id: str,
    paper_id: str,
    *,
    screening_stage: str,
    exclude_reason: str | None = None,
) -> dict[str, Any] | None:
    """Update PRISMA 2020 screening stage and optional exclude reason for a project paper."""
    stage = str(screening_stage or "").strip().lower()
    if stage not in _SCREENING_STAGE_SET:
        raise ValueError(
            f"无效的 PRISMA 筛选阶段：{screening_stage!r}（可选：{', '.join(SCREENING_STAGES)}）。"
        )
    now = time.time()
    ensure_r8_schema()
    with immediate_tx() as conn:
        existing = conn.execute(
            "SELECT * FROM project_papers WHERE project_id = ? AND id = ?",
            (project_id, paper_id),
        ).fetchone()
        if not existing:
            return None
        if exclude_reason is not None:
            reason = str(exclude_reason).strip()[:500]
        elif stage != "excluded":
            reason = ""
        else:
            reason = str(existing["exclude_reason"] or "")

        conn.execute(
            """
            UPDATE project_papers
            SET screening_stage = ?, exclude_reason = ?, updated_at = ?
            WHERE project_id = ? AND id = ?
            """,
            (stage, reason, now, project_id, paper_id),
        )
        row = conn.execute(
            "SELECT * FROM project_papers WHERE project_id = ? AND id = ?",
            (project_id, paper_id),
        ).fetchone()
        paper_dict = _paper_row_to_dict(row)
        if paper_dict:
            storage._attach_fulltext_pages(conn, [paper_dict])
        return paper_dict


def get_prisma_summary(project_id: str) -> dict[str, Any]:
    """Compute PRISMA 2020 four-stage counts and exclusion breakdown for a project."""
    with storage.get_conn() as conn:
        ensure_r8_schema(conn)
        rows = conn.execute(
            """
            SELECT COALESCE(NULLIF(screening_stage, ''), 'included') AS stage,
                   COALESCE(exclude_reason, '') AS reason,
                   COUNT(*) AS cnt
            FROM project_papers
            WHERE project_id = ?
            GROUP BY stage, reason
            """,
            (project_id,),
        ).fetchall()

    stages = {k: 0 for k in SCREENING_STAGES}
    reason_counts: dict[str, int] = {}
    for r in rows:
        st = str(r["stage"] or "included").lower()
        cnt = int(r["cnt"] or 0)
        if st not in stages:
            st = "included"
        stages[st] += cnt
        if st == "excluded":
            reason_label = str(r["reason"] or "").strip() or "未说明原因"
            reason_counts[reason_label] = reason_counts.get(reason_label, 0) + cnt

    total = sum(stages.values())
    excluded_reasons = [
        {"reason": k, "count": v}
        for k, v in sorted(reason_counts.items(), key=lambda kv: (-kv[1], kv[0]))
    ]
    funnel = {
        "identified": total,
        "screened": stages["screening"] + stages["eligibility"] + stages["included"] + stages["excluded"],
        "eligibility": stages["eligibility"] + stages["included"],
        "included": stages["included"],
        "excluded": stages["excluded"],
    }
    return {
        "project_id": project_id,
        "total": total,
        "stages": stages,
        "counts": dict(stages),
        "funnel": funnel,
        "excluded_reasons": excluded_reasons,
        "exclude_reasons": reason_counts,
    }


# ---------------------------------------------------------------------------
# Usage Telemetry & Project Budgets
# ---------------------------------------------------------------------------

def record_usage_log_r8(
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
    cached_tokens: int = 0,
    reasoning_tokens: int = 0,
    usage_estimated: bool = False,
    estimated_cost_usd: float = 0.0,
    latency_ms: int = 0,
    masked_count: int = 0,
    is_local: bool = False,
    job_id: str = "",
    budget_gate: str = "",
) -> dict[str, Any]:
    uid = "usg_" + uuid.uuid4().hex[:10]
    now = time.time()
    pt = max(0, int(prompt_tokens))
    ct = max(0, int(completion_tokens))
    tot = max(0, int(total_tokens) or (pt + ct))
    cached = max(0, int(cached_tokens))
    reasoning = max(0, int(reasoning_tokens))
    cost = round(max(0.0, float(estimated_cost_usd)), 6)
    with storage.get_conn() as conn:
        ensure_r8_schema(conn)
        conn.execute(
            """
            INSERT INTO usage_logs
            (id, source, provider, model, purpose, conversation_id, project_id,
             prompt_tokens, completion_tokens, total_tokens,
             cached_tokens, reasoning_tokens, usage_estimated,
             estimated_cost_usd, latency_ms, masked_count, is_local,
             job_id, budget_gate, created_at)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                uid,
                str(source or "native")[:32],
                str(provider or "openai")[:32],
                str(model or "")[:120],
                str(purpose or "chat")[:40],
                str(conversation_id or "")[:64],
                str(project_id or "default")[:64],
                pt,
                ct,
                tot,
                cached,
                reasoning,
                1 if usage_estimated else 0,
                cost,
                max(0, int(latency_ms)),
                max(0, int(masked_count)),
                1 if is_local else 0,
                str(job_id or "")[:64],
                str(budget_gate or "")[:32],
                now,
            ),
        )
    return {
        "id": uid,
        "prompt_tokens": pt,
        "completion_tokens": ct,
        "total_tokens": tot,
        "cached_tokens": cached,
        "reasoning_tokens": reasoning,
        "usage_estimated": bool(usage_estimated),
        "estimated_cost_usd": cost,
        "job_id": str(job_id or ""),
        "budget_gate": str(budget_gate or ""),
        "created_at": now,
    }


def _usage_row_dict(r: sqlite3.Row) -> dict[str, Any]:
    keys = set(r.keys())
    return {
        "id": r["id"],
        "source": r["source"],
        "provider": r["provider"],
        "model": r["model"],
        "purpose": r["purpose"],
        "conversation_id": r["conversation_id"],
        "project_id": r["project_id"],
        "prompt_tokens": int(r["prompt_tokens"] or 0),
        "completion_tokens": int(r["completion_tokens"] or 0),
        "total_tokens": int(r["total_tokens"] or 0),
        "cached_tokens": int(r["cached_tokens"] or 0) if "cached_tokens" in keys else 0,
        "reasoning_tokens": int(r["reasoning_tokens"] or 0) if "reasoning_tokens" in keys else 0,
        "usage_estimated": bool(r["usage_estimated"]) if "usage_estimated" in keys else False,
        "estimated_cost_usd": float(r["estimated_cost_usd"] or 0.0),
        "latency_ms": int(r["latency_ms"] or 0),
        "masked_count": int(r["masked_count"] or 0),
        "is_local": bool(r["is_local"]),
        "job_id": str(r["job_id"] or "") if "job_id" in keys else "",
        "budget_gate": str(r["budget_gate"] or "") if "budget_gate" in keys else "",
        "created_at": float(r["created_at"] or 0.0),
    }


def list_usage_logs_filtered(
    *,
    days: int | None = 30,
    conversation_id: str | None = None,
    project_id: str | None = None,
    since_ts: float | None = None,
    limit: int = 2000,
) -> list[dict[str, Any]]:
    with storage.get_conn() as conn:
        ensure_r8_schema(conn)
        clauses: list[str] = []
        params: list[Any] = []
        if since_ts is not None:
            clauses.append("created_at >= ?")
            params.append(float(since_ts))
        elif days is not None:
            cutoff = time.time() - max(1, min(365, int(days))) * 86400
            clauses.append("created_at >= ?")
            params.append(cutoff)
        if conversation_id is not None:
            clauses.append("conversation_id = ?")
            params.append(str(conversation_id))
        if project_id is not None:
            clauses.append("project_id = ?")
            params.append(str(project_id))
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        safe_limit = max(1, min(20000, int(limit)))
        rows = conn.execute(
            f"SELECT * FROM usage_logs {where_sql} ORDER BY created_at DESC LIMIT ?",
            (*params, safe_limit),
        ).fetchall()
        return [_usage_row_dict(r) for r in rows]


_USAGE_AGG_SELECT_SQL = """
    SELECT
        COALESCE(SUM(CASE
            WHEN COALESCE(usage_estimated, 0) = 0
            THEN CASE WHEN COALESCE(total_tokens, 0) > 0 THEN total_tokens ELSE COALESCE(prompt_tokens, 0) + COALESCE(completion_tokens, 0) END
            ELSE 0
        END), 0) AS provider_tokens,
        COALESCE(SUM(CASE
            WHEN COALESCE(usage_estimated, 0) != 0
            THEN CASE WHEN COALESCE(total_tokens, 0) > 0 THEN total_tokens ELSE COALESCE(prompt_tokens, 0) + COALESCE(completion_tokens, 0) END
            ELSE 0
        END), 0) AS estimated_tokens,
        COALESCE(SUM(CASE
            WHEN COALESCE(total_tokens, 0) > 0 THEN total_tokens
            ELSE COALESCE(prompt_tokens, 0) + COALESCE(completion_tokens, 0)
        END), 0) AS total_tokens,
        COUNT(*) AS total_calls,
        COALESCE(SUM(CASE
            WHEN COALESCE(usage_estimated, 0) = 0
             AND (COALESCE(total_tokens, 0) > 0 OR COALESCE(prompt_tokens, 0) > 0 OR COALESCE(completion_tokens, 0) > 0 OR COALESCE(cached_tokens, 0) > 0 OR COALESCE(reasoning_tokens, 0) > 0)
            THEN 1 ELSE 0
        END), 0) AS provider_reported_calls,
        COALESCE(SUM(CASE
            WHEN COALESCE(usage_estimated, 0) != 0
             AND (COALESCE(total_tokens, 0) > 0 OR COALESCE(prompt_tokens, 0) > 0 OR COALESCE(completion_tokens, 0) > 0 OR COALESCE(cached_tokens, 0) > 0 OR COALESCE(reasoning_tokens, 0) > 0)
            THEN 1 ELSE 0
        END), 0) AS estimated_calls,
        COALESCE(SUM(CASE
            WHEN COALESCE(is_local, 0) = 0
             AND COALESCE(estimated_cost_usd, 0.0) <= 0.0
             AND (COALESCE(total_tokens, 0) > 0 OR COALESCE(prompt_tokens, 0) > 0 OR COALESCE(completion_tokens, 0) > 0 OR COALESCE(cached_tokens, 0) > 0 OR COALESCE(reasoning_tokens, 0) > 0)
            THEN 1 ELSE 0
        END), 0) AS unpriced_calls,
        COALESCE(SUM(COALESCE(estimated_cost_usd, 0.0)), 0.0) AS estimated_cost_usd
    FROM usage_logs
"""


def _normalize_usage_agg_row(row: sqlite3.Row | None) -> dict[str, Any]:
    if not row:
        return {
            "provider_tokens": 0,
            "estimated_tokens": 0,
            "total_tokens": 0,
            "total_calls": 0,
            "provider_reported_calls": 0,
            "estimated_calls": 0,
            "unpriced_calls": 0,
            "estimated_cost_usd": 0.0,
        }
    return {
        "provider_tokens": int(row["provider_tokens"] or 0),
        "estimated_tokens": int(row["estimated_tokens"] or 0),
        "total_tokens": int(row["total_tokens"] or 0),
        "total_calls": int(row["total_calls"] or 0),
        "provider_reported_calls": int(row["provider_reported_calls"] or 0),
        "estimated_calls": int(row["estimated_calls"] or 0),
        "unpriced_calls": int(row["unpriced_calls"] or 0),
        "estimated_cost_usd": float(row["estimated_cost_usd"] or 0.0),
    }


def aggregate_usage_logs_since(since_ts: float) -> dict[str, Any]:
    """Aggregate usage logs since timestamp for today_global calculation.

    Returns aggregated metrics across ALL conversations since ``since_ts``.
    """
    with storage.get_conn() as conn:
        ensure_r8_schema(conn)
        row = conn.execute(
            f"{_USAGE_AGG_SELECT_SQL} WHERE created_at >= ?",
            (float(since_ts),),
        ).fetchone()
        return _normalize_usage_agg_row(row)


def aggregate_usage_logs_for_conversation(conversation_id: str, since_ts: float) -> dict[str, Any]:
    """Aggregate usage logs for a specific conversation since timestamp."""
    with storage.get_conn() as conn:
        ensure_r8_schema(conn)
        row = conn.execute(
            f"{_USAGE_AGG_SELECT_SQL} WHERE conversation_id = ? AND created_at >= ?",
            (str(conversation_id), float(since_ts)),
        ).fetchone()
        return _normalize_usage_agg_row(row)


def set_project_budget(
    project_id: str,
    *,
    period: str = "monthly",
    soft_usd: float = 0.0,
    hard_usd: float = 0.0,
) -> dict[str, Any]:
    clean_period = str(period or "monthly").strip().lower()
    if clean_period not in _BUDGET_PERIOD_SET:
        raise ValueError(f"不支持的预算周期：{period!r}（可选：{', '.join(BUDGET_PERIODS)}）。")
    soft = float(soft_usd or 0.0)
    hard = float(hard_usd or 0.0)
    if soft < 0 or hard < 0:
        raise ValueError("预算阈值不能为负数。")
    if soft > 0 and hard > 0 and soft > hard:
        raise ValueError("软上限 soft_usd 不能高于硬上限 hard_usd。")
    now = time.time()
    ensure_r8_schema()
    with immediate_tx() as conn:
        conn.execute(
            """
            INSERT INTO llm_budgets (project_id, period, soft_usd, hard_usd, updated_at)
            VALUES (?, ?, ?, ?, ?)
            ON CONFLICT(project_id, period) DO UPDATE SET
                soft_usd = excluded.soft_usd,
                hard_usd = excluded.hard_usd,
                updated_at = excluded.updated_at
            """,
            (project_id, clean_period, round(soft, 6), round(hard, 6), now),
        )
    return {
        "project_id": project_id,
        "period": clean_period,
        "soft_usd": round(soft, 6),
        "hard_usd": round(hard, 6),
        "configured": True,
        "updated_at": now,
    }


def get_project_budget(project_id: str, *, period: str = "monthly") -> dict[str, Any]:
    clean_period = str(period or "monthly").strip().lower()
    if clean_period not in _BUDGET_PERIOD_SET:
        raise ValueError(f"不支持的预算周期：{period!r}（可选：{', '.join(BUDGET_PERIODS)}）。")
    with storage.get_conn() as conn:
        ensure_r8_schema(conn)
        row = conn.execute(
            "SELECT * FROM llm_budgets WHERE project_id = ? AND period = ?",
            (project_id, clean_period),
        ).fetchone()
    if not row:
        return {
            "project_id": project_id,
            "period": clean_period,
            "soft_usd": 0.0,
            "hard_usd": 0.0,
            "configured": False,
            "updated_at": 0.0,
        }
    return {
        "project_id": str(row["project_id"]),
        "period": str(row["period"]),
        "soft_usd": float(row["soft_usd"] or 0.0),
        "hard_usd": float(row["hard_usd"] or 0.0),
        "configured": True,
        "updated_at": float(row["updated_at"] or 0.0),
    }


# ---------------------------------------------------------------------------
# Background Jobs Persistence
# ---------------------------------------------------------------------------

def _job_row_to_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if not row:
        return None
    payload = _decode_json(row["payload_json"], {})
    result = _decode_json(row["result_json"], {})
    return {
        "id": str(row["id"]),
        "project_id": str(row["project_id"]),
        "conversation_id": str(row["conversation_id"] or ""),
        "job_type": str(row["job_type"]),
        "title": str(row["title"] or ""),
        "status": str(row["status"]),
        "progress": float(row["progress"] or 0.0),
        "message": str(row["message"] or ""),
        "payload": payload if isinstance(payload, dict) else {},
        "result": result if isinstance(result, dict) else {},
        "error": str(row["error"] or ""),
        "cancel_requested": bool(row["cancel_requested"]),
        "may_incur_llm_cost": bool(row["may_incur_llm_cost"]),
        "created_at": float(row["created_at"] or 0.0),
        "started_at": float(row["started_at"] or 0.0),
        "updated_at": float(row["updated_at"] or 0.0),
        "finished_at": float(row["finished_at"] or 0.0),
    }


def create_job_record(
    *,
    job_id: str | None = None,
    project_id: str = "default",
    conversation_id: str = "",
    job_type: str = "generic",
    title: str = "",
    payload: dict[str, Any] | None = None,
    may_incur_llm_cost: bool = False,
) -> dict[str, Any]:
    jid = str(job_id or f"job_{uuid.uuid4().hex[:12]}")
    now = time.time()
    payload_str = json.dumps(payload or {}, ensure_ascii=False)
    ensure_r8_schema()
    with immediate_tx() as conn:
        conn.execute(
            """
            INSERT INTO background_jobs
            (id, project_id, conversation_id, job_type, title, status, progress,
             message, payload_json, result_json, error, cancel_requested,
             may_incur_llm_cost, created_at, started_at, updated_at, finished_at)
            VALUES (?, ?, ?, ?, ?, 'pending', 0.0, '', ?, '{}', '', 0, ?, ?, 0, ?, 0)
            """,
            (
                jid,
                str(project_id or "default")[:64],
                str(conversation_id or "")[:64],
                str(job_type or "generic")[:64],
                str(title or job_type or "后台任务")[:200],
                payload_str,
                1 if may_incur_llm_cost else 0,
                now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM background_jobs WHERE id = ?", (jid,)).fetchone()
        job = _job_row_to_dict(row)
        assert job is not None
        return job


def get_job_record(job_id: str) -> dict[str, Any] | None:
    with storage.get_conn() as conn:
        ensure_r8_schema(conn)
        row = conn.execute("SELECT * FROM background_jobs WHERE id = ?", (job_id,)).fetchone()
        return _job_row_to_dict(row)


def list_job_records(
    *,
    project_id: str | None = None,
    status: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    with storage.get_conn() as conn:
        ensure_r8_schema(conn)
        clauses: list[str] = []
        params: list[Any] = []
        if project_id is not None and str(project_id).strip():
            clauses.append("project_id = ?")
            params.append(str(project_id).strip())
        if status is not None and str(status).strip():
            st = str(status).strip().lower()
            # P1: 支持逗号分隔的状态列表及 queued/completed 别名（用于 active_only 契约闭合）
            raw_tokens = [s.strip() for s in st.split(",") if s.strip()]
            normalized_statuses: list[str] = []
            for tok in raw_tokens:
                mapped = _JOB_STATUS_ALIASES.get(tok, tok)
                if mapped not in _JOB_STATUS_SET:
                    raise ValueError(f"无效的任务状态：{status!r}")
                if mapped not in normalized_statuses:
                    normalized_statuses.append(mapped)
            if not normalized_statuses:
                raise ValueError(f"无效的任务状态：{status!r}")
            if len(normalized_statuses) == 1:
                clauses.append("status = ?")
                params.append(normalized_statuses[0])
            else:
                status_placeholders = ", ".join("?" * len(normalized_statuses))
                clauses.append(f"status IN ({status_placeholders})")
                params.extend(normalized_statuses)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        safe_limit = max(1, min(500, int(limit)))
        rows = conn.execute(
            f"SELECT * FROM background_jobs {where_sql} ORDER BY created_at DESC LIMIT ?",
            (*params, safe_limit),
        ).fetchall()
        return [j for j in (_job_row_to_dict(r) for r in rows) if j is not None]


def update_job_record(
    job_id: str,
    *,
    status: str | None = None,
    progress: float | None = None,
    message: str | None = None,
    result: dict[str, Any] | None = None,
    error: str | None = None,
    cancel_requested: bool | None = None,
    started_at: float | None = None,
    finished_at: float | None = None,
    expected_statuses: set[str] | None = None,
) -> dict[str, Any] | None:
    if status is not None and status not in _JOB_STATUS_SET:
        raise ValueError(f"无效的任务状态：{status!r}")
    now = time.time()
    ensure_r8_schema()
    with immediate_tx() as conn:
        row = conn.execute("SELECT * FROM background_jobs WHERE id = ?", (job_id,)).fetchone()
        if not row:
            return None
        cur_status = str(row["status"])
        if expected_statuses is not None and cur_status not in expected_statuses:
            return _job_row_to_dict(row)
        updates: dict[str, Any] = {"updated_at": now}
        if status is not None:
            updates["status"] = status
        if progress is not None:
            updates["progress"] = round(max(0.0, min(1.0, float(progress))), 4)
        if message is not None:
            updates["message"] = str(message)[:500]
        if result is not None:
            updates["result_json"] = json.dumps(result, ensure_ascii=False)
        if error is not None:
            updates["error"] = str(error)[:1000]
        if cancel_requested is not None:
            updates["cancel_requested"] = 1 if cancel_requested else 0
        if started_at is not None:
            updates["started_at"] = float(started_at)
        if finished_at is not None:
            updates["finished_at"] = float(finished_at)

        assign = ", ".join(f"{k} = ?" for k in updates)
        conn.execute(
            f"UPDATE background_jobs SET {assign} WHERE id = ?",
            (*updates.values(), job_id),
        )
        updated = conn.execute("SELECT * FROM background_jobs WHERE id = ?", (job_id,)).fetchone()
        return _job_row_to_dict(updated)


def recover_orphaned_job_records(
    *,
    live_job_ids: set[str] | None = None,
    project_id: str | None = None,
) -> list[dict[str, Any]]:
    """Transition orphaned `running` jobs to `interrupted` without ever replaying them."""
    live = live_job_ids or set()
    now = time.time()
    recovered: list[dict[str, Any]] = []
    ensure_r8_schema()
    with immediate_tx() as conn:
        clauses = ["status = 'running'"]
        params: list[Any] = []
        if project_id:
            clauses.append("project_id = ?")
            params.append(project_id)
        rows = conn.execute(
            f"SELECT * FROM background_jobs WHERE {' AND '.join(clauses)}",
            params,
        ).fetchall()
        for row in rows:
            jid = str(row["id"])
            if jid in live:
                continue
            reason = (
                "进程重启，后台任务已中断（可能触发 LLM 计费的任务严禁自动重放，请人工确认后重跑）。"
                if row["may_incur_llm_cost"]
                else "进程重启，后台任务已中断，未自动重放。"
            )
            conn.execute(
                """
                UPDATE background_jobs
                SET status = 'interrupted', error = ?, finished_at = ?, updated_at = ?
                WHERE id = ? AND status = 'running'
                """,
                (reason, now, now, jid),
            )
            upd = conn.execute("SELECT * FROM background_jobs WHERE id = ?", (jid,)).fetchone()
            item = _job_row_to_dict(upd)
            if item:
                recovered.append(item)
    return recovered


def cancel_active_job_records() -> list[str]:
    """Cancel all pending/running jobs in SQLite and return their job IDs."""
    now = time.time()
    ensure_r8_schema()
    with immediate_tx() as conn:
        rows = conn.execute(
            "SELECT id FROM background_jobs WHERE status IN ('pending', 'running')"
        ).fetchall()
        ids = [str(r["id"]) for r in rows]
        if ids:
            placeholders = ",".join("?" for _ in ids)
            conn.execute(
                f"""
                UPDATE background_jobs
                SET status = 'cancelled', cancel_requested = 1,
                    message = '全局急停已终止任务', finished_at = ?, updated_at = ?
                WHERE id IN ({placeholders}) AND status IN ('pending', 'running')
                """,
                (now, now, *ids),
            )
        return ids
