"""Round 8: Persistent statistical analysis runs and minimal entity version lineage.

Provides:
- SQLite ``BEGIN IMMEDIATE`` write-lock protection with exponential busy-retry
- Idempotent table initialization for ``analysis_runs`` and ``entity_lineage``
- Canonical SHA-256 fingerprinting for statistical inputs, crystals, papers, and matrix cells
- Lazy staleness detection across upstream entities and explicit acknowledgement refresh
"""
from __future__ import annotations

from contextlib import contextmanager
import hashlib
import json
import logging
import math
import sqlite3
import time
import uuid
from typing import Any, Callable, Iterator, TypeVar

from .. import storage

logger = logging.getLogger(__name__)

T = TypeVar("T")

VALID_ANALYSIS_KINDS = frozenset({"stats_test", "curve_fit", "custom"})
VALID_SOURCE_KINDS = frozenset({"analysis_run", "crystal", "paper", "matrix_cell"})


def _now() -> float:
    return time.time()


def _to_json_safe(value: Any) -> Any:
    """Recursively normalize Python / NumPy values into deterministic JSON-serializable form."""
    if value is None or isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        if math.isnan(value):
            return "NaN"
        if math.isinf(value):
            return "Inf" if value > 0 else "-Inf"
        return value
    # Support numpy scalars/arrays without hard-importing numpy
    if hasattr(value, "tolist") and callable(value.tolist):
        try:
            return _to_json_safe(value.tolist())
        except (TypeError, ValueError, AttributeError) as exc:
            logger.debug("tolist() conversion failed for %s: %s", type(value).__name__, exc)
    if hasattr(value, "item") and callable(value.item):
        try:
            return _to_json_safe(value.item())
        except (TypeError, ValueError, AttributeError) as exc:
            logger.debug("item() conversion failed for %s: %s", type(value).__name__, exc)
    if isinstance(value, dict):
        return {str(k): _to_json_safe(v) for k, v in sorted(value.items(), key=lambda kv: str(kv[0]))}
    if isinstance(value, (list, tuple)):
        return [_to_json_safe(v) for v in value]
    if isinstance(value, set):
        return sorted((_to_json_safe(v) for v in value), key=lambda x: json.dumps(x, sort_keys=True, ensure_ascii=False))
    return str(value)


def canonical_json(value: Any) -> str:
    return json.dumps(
        _to_json_safe(value),
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
    )


def compute_canonical_sha256(value: Any) -> str:
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def run_with_busy_retry(
    fn: Callable[[], T],
    *,
    max_attempts: int = 6,
    base_delay: float = 0.04,
) -> T:
    """Execute ``fn`` with exponential backoff when SQLite reports database busy/locked."""
    attempts = max(1, int(max_attempts))
    for attempt in range(attempts):
        try:
            return fn()
        except sqlite3.OperationalError as exc:
            msg = str(exc).lower()
            if ("locked" in msg or "busy" in msg) and attempt + 1 < attempts:
                time.sleep(base_delay * (2 ** attempt))
                continue
            raise
    raise RuntimeError("Unreachable retry loop exit")


@contextmanager
def immediate_tx() -> Iterator[sqlite3.Connection]:
    """Open an explicit SQLite ``BEGIN IMMEDIATE`` transaction for race-free writes."""
    storage.ensure_directories()
    conn = sqlite3.connect(
        str(storage.DB_PATH),
        timeout=30.0,
        check_same_thread=False,
        isolation_level=None,
    )
    conn.row_factory = sqlite3.Row
    try:
        conn.execute("PRAGMA journal_mode=WAL;")
        conn.execute("PRAGMA busy_timeout=15000;")
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.execute("COMMIT")
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except sqlite3.Error as rb_exc:
            logger.debug("SQLite ROLLBACK skipped after transaction error: %s", rb_exc)
        raise
    finally:
        conn.close()


def _create_tables_on_conn(conn: sqlite3.Connection) -> None:
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS analysis_runs (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL DEFAULT 'default',
            kind TEXT NOT NULL DEFAULT 'stats_test',
            test_type TEXT NOT NULL DEFAULT '',
            dataset_label TEXT NOT NULL DEFAULT '',
            data_sha256 TEXT NOT NULL DEFAULT '',
            params_json TEXT NOT NULL DEFAULT '{}',
            input_snapshot_json TEXT NOT NULL DEFAULT '{}',
            result_json TEXT NOT NULL DEFAULT '{}',
            summary_text TEXT NOT NULL DEFAULT '',
            repro_code TEXT NOT NULL DEFAULT '',
            created_at REAL NOT NULL
        )
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_analysis_runs_project
            ON analysis_runs(project_id, created_at DESC)
        """
    )
    conn.execute(
        """
        CREATE TABLE IF NOT EXISTS entity_lineage (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL DEFAULT 'default',
            source_kind TEXT NOT NULL,
            source_id TEXT NOT NULL,
            source_label TEXT NOT NULL DEFAULT '',
            target_kind TEXT NOT NULL,
            target_id TEXT NOT NULL,
            target_label TEXT NOT NULL DEFAULT '',
            recorded_source_sha256 TEXT NOT NULL DEFAULT '',
            stale INTEGER NOT NULL DEFAULT 0,
            reason TEXT NOT NULL DEFAULT '',
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL,
            confirmed_at REAL NOT NULL DEFAULT 0
        )
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_entity_lineage_project
            ON entity_lineage(project_id, stale, updated_at DESC)
        """
    )
    conn.execute(
        """
        CREATE INDEX IF NOT EXISTS idx_entity_lineage_source
            ON entity_lineage(source_kind, source_id)
        """
    )


def init_analysis_lineage_tables(conn: sqlite3.Connection | None = None) -> None:
    """Idempotently create ``analysis_runs`` and ``entity_lineage`` tables."""
    if conn is not None:
        _create_tables_on_conn(conn)
        return

    def _op() -> None:
        with immediate_tx() as tx:
            _create_tables_on_conn(tx)

    run_with_busy_retry(_op)


def _table_exists(conn: sqlite3.Connection, table_name: str) -> bool:
    row = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?",
        (table_name,),
    ).fetchone()
    return row is not None


def _safe_json_loads(raw: Any, fallback: Any) -> Any:
    if isinstance(raw, (dict, list)):
        return raw
    try:
        return json.loads(str(raw or ""))
    except (TypeError, ValueError):
        return fallback


def _analysis_run_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if not row:
        return None
    d = dict(row)
    d["params"] = _safe_json_loads(d.pop("params_json", "{}"), {})
    d["input_snapshot"] = _safe_json_loads(d.pop("input_snapshot_json", "{}"), {})
    d["result"] = _safe_json_loads(d.pop("result_json", "{}"), {})
    return d


def _lineage_edge_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if not row:
        return None
    d = dict(row)
    d["stale"] = bool(d.get("stale", 0))
    return d


def create_analysis_run(
    *,
    project_id: str,
    kind: str,
    test_type: str,
    dataset_label: str = "",
    data_sha256: str = "",
    params: dict[str, Any] | None = None,
    input_snapshot: dict[str, Any] | None = None,
    result: dict[str, Any] | None = None,
    summary_text: str = "",
    repro_code: str = "",
) -> dict[str, Any]:
    """Persist a real statistical test or curve fitting run with canonical data SHA-256."""
    pid = str(project_id or "").strip()
    if not pid:
        raise ValueError("project_id 不能为空。")
    clean_kind = str(kind or "stats_test").strip().lower()
    if clean_kind not in VALID_ANALYSIS_KINDS:
        clean_kind = "custom"
    clean_type = str(test_type or "").strip()[:120]
    clean_label = str(dataset_label or "").strip()[:240]
    snap = input_snapshot if isinstance(input_snapshot, dict) else {}
    computed_sha = str(data_sha256 or "").strip() or compute_canonical_sha256(snap)
    rid = f"arun_{uuid.uuid4().hex[:14]}"
    now = _now()

    params_str = canonical_json(params or {})
    snap_str = canonical_json(snap)
    result_str = canonical_json(result or {})
    clean_summary = str(summary_text or "").strip()[:4000]
    clean_repro = str(repro_code or "")[:20000]

    def _op() -> dict[str, Any]:
        with immediate_tx() as conn:
            _create_tables_on_conn(conn)
            conn.execute(
                """
                INSERT INTO analysis_runs (
                    id, project_id, kind, test_type, dataset_label, data_sha256,
                    params_json, input_snapshot_json, result_json, summary_text,
                    repro_code, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    rid,
                    pid,
                    clean_kind,
                    clean_type,
                    clean_label,
                    computed_sha,
                    params_str,
                    snap_str,
                    result_str,
                    clean_summary,
                    clean_repro,
                    now,
                ),
            )
            row = conn.execute("SELECT * FROM analysis_runs WHERE id = ?", (rid,)).fetchone()
            item = _analysis_run_dict(row)
            assert item is not None
            return item

    return run_with_busy_retry(_op)


def list_analysis_runs(
    project_id: str,
    *,
    kind: str | None = None,
    limit: int = 50,
) -> tuple[list[dict[str, Any]], int]:
    pid = str(project_id or "").strip()
    if not pid:
        return [], 0
    safe_limit = max(1, min(200, int(limit)))
    clauses = ["project_id = ?"]
    params: list[Any] = [pid]
    clean_kind = str(kind or "").strip().lower()
    if clean_kind and clean_kind != "all":
        clauses.append("kind = ?")
        params.append(clean_kind)
    where = " AND ".join(clauses)

    init_analysis_lineage_tables()
    with storage.get_conn() as conn:
        total = int(
            conn.execute(f"SELECT COUNT(*) FROM analysis_runs WHERE {where}", params).fetchone()[0]
        )
        rows = conn.execute(
            f"""
            SELECT * FROM analysis_runs
            WHERE {where}
            ORDER BY created_at DESC
            LIMIT ?
            """,
            [*params, safe_limit],
        ).fetchall()
    items = [item for r in rows if (item := _analysis_run_dict(r)) is not None]
    return items, total


def get_analysis_run(project_id: str, run_id: str) -> dict[str, Any] | None:
    """Strictly scope analysis run retrieval by ``project_id`` to prevent cross-project IDOR."""
    pid = str(project_id or "").strip()
    rid = str(run_id or "").strip()
    if not pid or not rid:
        return None
    init_analysis_lineage_tables()
    with storage.get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM analysis_runs WHERE id = ? AND project_id = ?",
            (rid, pid),
        ).fetchone()
    return _analysis_run_dict(row)


def find_analysis_run_owner(run_id: str) -> str | None:
    """Return owning ``project_id`` for ``run_id``, or ``None`` if absent."""
    rid = str(run_id or "").strip()
    if not rid:
        return None
    init_analysis_lineage_tables()
    with storage.get_conn() as conn:
        row = conn.execute("SELECT project_id FROM analysis_runs WHERE id = ?", (rid,)).fetchone()
    return str(row["project_id"]) if row else None


def _parse_matrix_cell_source_id(source_id: str) -> tuple[str, str | None, str | None]:
    raw = str(source_id or "").strip()
    for sep in ("::", "|"):
        if sep in raw:
            parts = raw.split(sep, 2)
            if len(parts) == 3:
                return parts[0].strip(), parts[1].strip(), parts[2]
    if raw.count(":") >= 2:
        parts = raw.split(":", 2)
        return parts[0].strip(), parts[1].strip(), parts[2]
    return raw, None, None


def compute_source_entity_sha256(
    conn: sqlite3.Connection,
    project_id: str,
    source_kind: str,
    source_id: str,
) -> tuple[str | None, str]:
    """Compute current canonical SHA-256 of an upstream entity.

    Returns ``(current_sha256_or_None_if_missing, reason_hint)``.
    """
    kind = str(source_kind or "").strip().lower()
    sid = str(source_id or "").strip()
    pid = str(project_id or "").strip()
    if not sid:
        return None, "source_missing"

    if kind == "analysis_run":
        if not _table_exists(conn, "analysis_runs"):
            return None, "source_deleted"
        row = conn.execute(
            "SELECT data_sha256, params_json, result_json FROM analysis_runs WHERE id = ? AND project_id = ?",
            (sid, pid),
        ).fetchone()
        if not row:
            return None, "source_deleted"
        sha = str(row["data_sha256"] or "").strip()
        if sha:
            return sha, ""
        return compute_canonical_sha256(
            {
                "params": _safe_json_loads(row["params_json"], {}),
                "result": _safe_json_loads(row["result_json"], {}),
            }
        ), ""

    if kind == "crystal":
        if not _table_exists(conn, "research_crystals"):
            return None, "source_deleted"
        row = conn.execute(
            """
            SELECT title, content, evidence_quote, source_kind, citation_key,
                   source_uri, source_label, status
            FROM research_crystals
            WHERE id = ? AND (project_id = ? OR scope = 'global')
            """,
            (sid, pid),
        ).fetchone()
        if not row:
            return None, "source_deleted"
        from .. import crystals as crystals_mod

        cur_sha = crystals_mod.compute_crystal_content_sha256(
            title=str(row["title"] or ""),
            content=str(row["content"] or ""),
            evidence_quote=str(row["evidence_quote"] or ""),
            source_kind=str(row["source_kind"] or "research_note"),
            citation_key=str(row["citation_key"] or ""),
            source_uri=str(row["source_uri"] or ""),
            source_label=str(row["source_label"] or ""),
        )
        hint = "crystal_superseded" if str(row["status"] or "") == "superseded" else ""
        return cur_sha, hint

    if kind == "paper":
        if not _table_exists(conn, "project_papers"):
            return None, "source_deleted"
        row = conn.execute(
            """
            SELECT title, authors_json, year, journal, doi, abstract,
                   fulltext_status, chunk_count, bibtex_key
            FROM project_papers
            WHERE id = ? AND project_id = ?
            """,
            (sid, pid),
        ).fetchone()
        if not row:
            return None, "source_deleted"
        return compute_canonical_sha256(dict(row)), ""

    if kind == "matrix_cell":
        if not _table_exists(conn, "literature_matrices"):
            return None, "source_deleted"
        matrix_id, paper_id, col_name = _parse_matrix_cell_source_id(sid)
        row = conn.execute(
            "SELECT columns_json, rows_json FROM literature_matrices WHERE id = ? AND project_id = ?",
            (matrix_id, pid),
        ).fetchone()
        if not row:
            return None, "source_deleted"
        if paper_id is None or col_name is None:
            return compute_canonical_sha256(
                {
                    "columns": _safe_json_loads(row["columns_json"], []),
                    "rows": _safe_json_loads(row["rows_json"], []),
                }
            ), ""
        rows_data = _safe_json_loads(row["rows_json"], [])
        if not isinstance(rows_data, list):
            return None, "source_deleted"
        for mrow in rows_data:
            if isinstance(mrow, dict) and str(mrow.get("paper_id") or "").strip() == paper_id:
                cells = mrow.get("cells")
                if isinstance(cells, dict) and col_name in cells:
                    cell = cells[col_name]
                    if isinstance(cell, dict):
                        fingerprint_obj = {
                            "value": str(cell.get("value") or ""),
                            "exact_quote": str(cell.get("exact_quote") or ""),
                            "verified": bool(cell.get("verified")),
                            "manual_verified": bool(cell.get("manual_verified")),
                            "quote_verified": bool(cell.get("quote_verified")),
                            "flag_note": str(cell.get("flag_note") or ""),
                        }
                    else:
                        fingerprint_obj = {"value": str(cell or "")}
                    return compute_canonical_sha256(fingerprint_obj), ""
        return None, "source_deleted"

    return None, "unsupported_source_kind"


def record_lineage_edge(
    *,
    project_id: str,
    source_kind: str,
    source_id: str,
    source_label: str = "",
    target_kind: str,
    target_id: str,
    target_label: str = "",
    recorded_source_sha256: str | None = None,
) -> dict[str, Any]:
    """Create or update a directed upstream -> downstream lineage edge."""
    pid = str(project_id or "").strip()
    sk = str(source_kind or "").strip().lower()
    sid = str(source_id or "").strip()
    tk = str(target_kind or "").strip().lower()
    tid = str(target_id or "").strip()
    if not pid or not sk or not sid or not tk or not tid:
        raise ValueError("血缘边缺少必要标识字段（project_id/source/target）。")

    now = _now()

    def _op() -> dict[str, Any]:
        with immediate_tx() as conn:
            _create_tables_on_conn(conn)
            sha = str(recorded_source_sha256 or "").strip()
            if not sha:
                computed, _ = compute_source_entity_sha256(conn, pid, sk, sid)
                sha = computed or ""

            existing = conn.execute(
                """
                SELECT id FROM entity_lineage
                WHERE project_id = ? AND source_kind = ? AND source_id = ?
                  AND target_kind = ? AND target_id = ?
                """,
                (pid, sk, sid, tk, tid),
            ).fetchone()
            if existing:
                eid = str(existing["id"])
                conn.execute(
                    """
                    UPDATE entity_lineage
                    SET source_label = ?, target_label = ?, recorded_source_sha256 = ?,
                        stale = 0, reason = '', updated_at = ?
                    WHERE id = ?
                    """,
                    (
                        str(source_label or "").strip()[:240],
                        str(target_label or "").strip()[:240],
                        sha,
                        now,
                        eid,
                    ),
                )
            else:
                eid = f"lin_{uuid.uuid4().hex[:14]}"
                conn.execute(
                    """
                    INSERT INTO entity_lineage (
                        id, project_id, source_kind, source_id, source_label,
                        target_kind, target_id, target_label, recorded_source_sha256,
                        stale, reason, created_at, updated_at, confirmed_at
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, '', ?, ?, 0)
                    """,
                    (
                        eid,
                        pid,
                        sk,
                        sid,
                        str(source_label or "").strip()[:240],
                        tk,
                        tid,
                        str(target_label or "").strip()[:240],
                        sha,
                        now,
                        now,
                    ),
                )
            row = conn.execute("SELECT * FROM entity_lineage WHERE id = ?", (eid,)).fetchone()
            edge = _lineage_edge_dict(row)
            assert edge is not None
            return edge

    return run_with_busy_retry(_op)


def mark_dependents_stale(
    *,
    source_kind: str,
    source_id: str,
    current_sha256: str = "",
    reason: str = "source_modified",
    project_id: str | None = None,
    batch_size: int | None = None,  # P1: 批量更新保护避免超大项目 OOM
    max_updates: int = 10000,  # P1: 默认最大更新数保护
) -> int:
    """Eagerly flag downstream lineage edges as stale when an upstream source mutates.

    P1: 批量更新增加分批/上限保护避免超大项目 OOM。默认 max_updates=10000。
    """
    sk = str(source_kind or "").strip().lower()
    sid = str(source_id or "").strip()
    if not sk or not sid:
        return 0
    now = _now()
    clean_reason = str(reason or "source_modified").strip()[:160]
    batch_sz = max(1, min(500, int(batch_size) if batch_size is not None else 500))  # P1: 分批大小，严格受限于 SQLite 参数上限
    max_upd = max(1, min(100000, int(max_updates)))  # P1: 保证在合理范围内

    def _op() -> int:
        with immediate_tx() as conn:
            _create_tables_on_conn(conn)
            clauses = ["source_kind = ?", "source_id = ?"]
            params: list[Any] = [sk, sid]
            if project_id:
                clauses.append("project_id = ?")
                params.append(str(project_id).strip())
            if current_sha256:
                clauses.append("(recorded_source_sha256 != ? OR stale = 0)")
                params.append(str(current_sha256).strip())

            # P1: 基于 rowid 游标分批更新，避免超大项目 OOM 且不漏行
            total_updated = 0
            last_rowid = 0
            where_sql = " AND ".join(clauses)
            while total_updated < max_upd:
                step_limit = min(batch_sz, max_upd - total_updated)
                rows = conn.execute(
                    f"""
                    SELECT rowid FROM entity_lineage
                    WHERE {where_sql} AND rowid > ?
                    ORDER BY rowid ASC
                    LIMIT ?
                    """,
                    [*params, last_rowid, step_limit],
                ).fetchall()
                if not rows:
                    break
                rowids = [int(r[0]) for r in rows]
                last_rowid = rowids[-1]
                placeholders = ", ".join("?" * len(rowids))
                cur = conn.execute(
                    f"""
                    UPDATE entity_lineage
                    SET stale = 1, reason = ?, updated_at = ?
                    WHERE rowid IN ({placeholders})
                    """,
                    [clean_reason, now, *rowids],
                )
                total_updated += int(cur.rowcount or 0)
                if len(rowids) < step_limit:
                    break

            return total_updated

    return run_with_busy_retry(_op)


def list_stale_lineage(project_id: str) -> list[dict[str, Any]]:
    """Lazily verify every lineage edge in ``project_id`` and return all stale edges.

    Compares each upstream source's current SHA-256 (supporting ``analysis_run``,
    ``crystal``, ``paper``, and ``matrix_cell``) against ``recorded_source_sha256``.
    Any mismatch or missing source is persisted as ``stale=1`` and returned.
    """
    pid = str(project_id or "").strip()
    if not pid:
        return []
    init_analysis_lineage_tables()

    stale_items: list[dict[str, Any]] = []
    updates_to_persist: list[tuple[str, float, str]] = []
    now = _now()

    with storage.get_conn() as conn:
        rows = conn.execute(
            """
            SELECT * FROM entity_lineage
            WHERE project_id = ?
            ORDER BY updated_at DESC, created_at DESC
            """,
            (pid,),
        ).fetchall()

        for row in rows:
            edge = _lineage_edge_dict(row)
            assert edge is not None
            sk = str(edge.get("source_kind") or "").strip().lower()
            sid = str(edge.get("source_id") or "").strip()
            recorded = str(edge.get("recorded_source_sha256") or "").strip()
            is_stale = bool(edge.get("stale"))
            reason = str(edge.get("reason") or "").strip()
            current_sha: str | None = recorded

            if sk in VALID_SOURCE_KINDS:
                current_sha, hint = compute_source_entity_sha256(conn, pid, sk, sid)
                if current_sha is None:
                    new_reason = hint or "source_deleted"
                    if not is_stale or reason != new_reason:
                        updates_to_persist.append((new_reason, now, edge["id"]))
                    is_stale = True
                    reason = new_reason
                elif recorded and current_sha != recorded:
                    new_reason = hint or "source_hash_changed"
                    if not is_stale or reason != new_reason:
                        updates_to_persist.append((new_reason, now, edge["id"]))
                    is_stale = True
                    reason = new_reason
                elif hint == "crystal_superseded":
                    if not is_stale or reason != hint:
                        updates_to_persist.append((hint, now, edge["id"]))
                    is_stale = True
                    reason = hint

            if is_stale:
                edge["stale"] = True
                edge["reason"] = reason or "source_hash_changed"
                edge["current_source_sha256"] = current_sha or ""
                stale_items.append(edge)

    if updates_to_persist:
        def _persist() -> None:
            with immediate_tx() as tx:
                _create_tables_on_conn(tx)
                for new_reason, ts, eid in updates_to_persist:
                    tx.execute(
                        """
                        UPDATE entity_lineage
                        SET stale = 1, reason = ?, updated_at = ?
                        WHERE id = ? AND project_id = ?
                        """,
                        (new_reason, ts, eid, pid),
                    )

        run_with_busy_retry(_persist)

    return stale_items


def list_lineage_edges_for_targets(
    project_id: str,
    *,
    source_kind: str | None = None,
    target_ids: set[str] | None = None,
) -> list[dict[str, Any]]:
    """Query lineage edges for a project, optionally filtered by source kind and target IDs."""
    pid = str(project_id or "").strip()
    if not pid:
        return []
    init_analysis_lineage_tables()
    clauses = ["project_id = ?"]
    params: list[Any] = [pid]
    if source_kind:
        clauses.append("source_kind = ?")
        params.append(str(source_kind).strip().lower())
    with storage.get_conn() as conn:
        rows = conn.execute(
            f"SELECT * FROM entity_lineage WHERE {' AND '.join(clauses)} ORDER BY updated_at DESC",
            params,
        ).fetchall()
    out = [e for r in rows if (e := _lineage_edge_dict(r)) is not None]
    if target_ids is not None:
        out = [e for e in out if str(e.get("target_id") or "") in target_ids]
    return out


def ack_lineage_edge(project_id: str, edge_id: str) -> dict[str, Any] | None:
    """Acknowledge a lineage edge: refresh ``recorded_source_sha256`` and clear ``stale=0``."""
    pid = str(project_id or "").strip()
    eid = str(edge_id or "").strip()
    if not pid or not eid:
        return None
    now = _now()

    def _op() -> dict[str, Any] | None:
        with immediate_tx() as conn:
            _create_tables_on_conn(conn)
            row = conn.execute(
                "SELECT * FROM entity_lineage WHERE id = ? AND project_id = ?",
                (eid, pid),
            ).fetchone()
            if not row:
                return None
            sk = str(row["source_kind"] or "").strip().lower()
            sid = str(row["source_id"] or "").strip()
            next_sha = str(row["recorded_source_sha256"] or "").strip()
            if sk in VALID_SOURCE_KINDS:
                cur_sha, _ = compute_source_entity_sha256(conn, pid, sk, sid)
                if cur_sha:
                    next_sha = cur_sha
            conn.execute(
                """
                UPDATE entity_lineage
                SET recorded_source_sha256 = ?, stale = 0, reason = '',
                    confirmed_at = ?, updated_at = ?
                WHERE id = ? AND project_id = ?
                """,
                (next_sha, now, now, eid, pid),
            )
            updated = conn.execute(
                "SELECT * FROM entity_lineage WHERE id = ? AND project_id = ?",
                (eid, pid),
            ).fetchone()
            return _lineage_edge_dict(updated)

    return run_with_busy_retry(_op)
