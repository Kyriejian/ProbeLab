"""Round 7: Research Crystals — Academic-grade verified scientific memory lifecycle.

Crystals follow a strict epistemic lifecycle:
- `candidate`: Created by AI tools or unreviewed extraction; NEVER auto-injected into agent context.
- `verified`: Explicitly verified by a researcher (or manually authored / bridged from a confirmed knowledge card);
  eligible for automatic recall when `auto_recall=1`.
- `superseded`: Replaced by a newer crystal (`supersedes_id` linkage); excluded from automatic recall.
"""
from __future__ import annotations

import hashlib
import json
import logging
import re
import sqlite3
import time
import uuid
from typing import Any

from . import storage

logger = logging.getLogger(__name__)

VALID_SCOPES = frozenset({"project", "global"})
VALID_CRYSTAL_TYPES = frozenset(
    {"insight", "formula", "protocol", "dataset_fact", "pitfall", "literature_note"}
)
VALID_STATUSES = frozenset({"candidate", "verified", "superseded"})
VALID_SOURCE_KINDS = frozenset(
    {
        "literature_quote",
        "statistical_result",
        "repro_verification",
        "figure_artifact",
        "research_note",
    }
)


def compute_crystal_content_sha256(
    *,
    title: str = "",
    content: str = "",
    evidence_quote: str = "",
    source_kind: str = "research_note",
    origin_type: str | None = None,
    citation_key: str = "",
    source_uri: str = "",
    source_label: str = "",
    source_ref: str | None = None,
) -> str:
    """Compute canonical SHA-256 over a crystal's scientific content fields."""
    norm_origin = (
        str(origin_type).strip().lower()
        if origin_type is not None
        else ("literature" if str(source_kind or "").strip().lower() == "literature_quote" else "internal")
    )
    norm_source_ref = (
        str(source_ref).strip()
        if source_ref is not None
        else "|".join([str(source_uri or "").strip(), str(source_label or "").strip()])
    )
    payload = {
        "title": str(title or "").strip(),
        "content": str(content or "").strip(),
        "evidence_quote": str(evidence_quote or "").strip(),
        "origin_type": norm_origin,
        "citation_key": str(citation_key or "").strip(),
        "source_ref": norm_source_ref,
    }
    raw = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def init_crystals_table(conn: sqlite3.Connection) -> None:
    """Idempotently create the research_crystals table, version-binding columns, and indexes."""
    conn.executescript(
        """
        CREATE TABLE IF NOT EXISTS research_crystals (
            id TEXT PRIMARY KEY,
            project_id TEXT NOT NULL DEFAULT 'default',
            scope TEXT NOT NULL DEFAULT 'project',
            crystal_type TEXT NOT NULL DEFAULT 'insight',
            status TEXT NOT NULL DEFAULT 'candidate',
            source_kind TEXT NOT NULL DEFAULT 'research_note',
            title TEXT NOT NULL,
            content TEXT NOT NULL DEFAULT '',
            evidence_quote TEXT NOT NULL DEFAULT '',
            source_uri TEXT NOT NULL DEFAULT '',
            source_label TEXT NOT NULL DEFAULT '',
            citation_key TEXT NOT NULL DEFAULT '',
            supersedes_id TEXT NOT NULL DEFAULT '',
            tags_json TEXT NOT NULL DEFAULT '[]',
            pinned INTEGER NOT NULL DEFAULT 0,
            auto_recall INTEGER NOT NULL DEFAULT 1,
            usage_count INTEGER NOT NULL DEFAULT 0,
            content_sha256 TEXT NOT NULL DEFAULT '',
            verified_content_hash TEXT NOT NULL DEFAULT '',
            verification_invalidated_reason TEXT NOT NULL DEFAULT '',
            created_at REAL NOT NULL,
            updated_at REAL NOT NULL
        );

        CREATE INDEX IF NOT EXISTS idx_research_crystals_project
            ON research_crystals(project_id, status, pinned DESC, updated_at DESC);
        CREATE INDEX IF NOT EXISTS idx_research_crystals_scope
            ON research_crystals(scope, status, auto_recall, pinned DESC);
        """
    )
    existing_cols = {
        str(r[1])
        for r in conn.execute("PRAGMA table_info(research_crystals)").fetchall()
    }
    for col_name in (
        "content_sha256",
        "verified_content_hash",
        "verification_invalidated_reason",
    ):
        if col_name not in existing_cols:
            conn.execute(
                f"ALTER TABLE research_crystals ADD COLUMN {col_name} TEXT NOT NULL DEFAULT ''"
            )


def _now() -> float:
    return time.time()


def _clean_tags(tags: list[str] | None) -> list[str]:
    if not tags:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for raw in tags:
        t = str(raw or "").strip()[:60]
        if t and t.lower() not in seen:
            seen.add(t.lower())
            out.append(t)
        if len(out) >= 24:
            break
    return out


def _crystal_dict(row: sqlite3.Row | None) -> dict[str, Any] | None:
    if not row:
        return None
    d = dict(row)
    raw_tags = d.pop("tags_json", "[]") or "[]"
    try:
        parsed_tags = json.loads(raw_tags)
    except (TypeError, ValueError):
        parsed_tags = []
    d["tags"] = parsed_tags if isinstance(parsed_tags, list) else []
    d["pinned"] = bool(d.get("pinned", 0))
    d["auto_recall"] = bool(d.get("auto_recall", 1))
    d["usage_count"] = max(0, int(d.get("usage_count") or 0))
    d["source_origin_label"] = (
        "文献摘录" if d.get("source_kind") == "literature_quote" else "内部结晶"
    )
    d["origin_type"] = (
        "literature" if d.get("source_kind") == "literature_quote" else "internal"
    )
    computed_sha = compute_crystal_content_sha256(
        title=str(d.get("title") or ""),
        content=str(d.get("content") or ""),
        evidence_quote=str(d.get("evidence_quote") or ""),
        source_kind=str(d.get("source_kind") or "research_note"),
        citation_key=str(d.get("citation_key") or ""),
        source_uri=str(d.get("source_uri") or ""),
        source_label=str(d.get("source_label") or ""),
    )
    d["content_sha256"] = str(d.get("content_sha256") or "").strip() or computed_sha
    d["verified_content_hash"] = str(d.get("verified_content_hash") or "").strip()
    d["verification_invalidated_reason"] = str(
        d.get("verification_invalidated_reason") or ""
    ).strip()
    d["verification_invalidated"] = bool(d["verification_invalidated_reason"])
    return d


def _validate_enum(value: str, allowed: frozenset[str], field_name: str) -> str:
    clean = str(value or "").strip().lower()
    if clean not in allowed:
        raise ValueError(f"非法的 {field_name}：{value!r}，可选值：{sorted(allowed)}")
    return clean


def _normalize_doi(raw: str) -> str:
    return (
        re.sub(r"^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", str(raw or "").strip(), flags=re.I)
        .rstrip(".,;)")
        .casefold()
    )


def _ensure_table() -> None:
    with storage.get_conn() as conn:
        init_crystals_table(conn)


def create_crystal(
    *,
    project_id: str = "default",
    scope: str = "project",
    crystal_type: str = "insight",
    status: str = "candidate",
    source_kind: str = "research_note",
    title: str,
    content: str = "",
    evidence_quote: str = "",
    source_uri: str = "",
    source_label: str = "",
    citation_key: str = "",
    supersedes_id: str = "",
    tags: list[str] | None = None,
    pinned: bool = False,
    auto_recall: bool = True,
) -> dict[str, Any]:
    """Create a research crystal and optionally supersede an older crystal."""
    clean_title = str(title or "").strip()[:260]
    if not clean_title:
        raise ValueError("科研结晶标题不能为空。")
    clean_scope = _validate_enum(scope or "project", VALID_SCOPES, "scope")
    clean_type = _validate_enum(crystal_type or "insight", VALID_CRYSTAL_TYPES, "crystal_type")
    clean_status = _validate_enum(status or "candidate", VALID_STATUSES, "status")
    clean_source_kind = _validate_enum(source_kind or "research_note", VALID_SOURCE_KINDS, "source_kind")

    pid = str(project_id or "default").strip() or "default"
    clean_content = str(content or "").strip()[:12000]
    clean_quote = str(evidence_quote or "").strip()[:4000]
    clean_uri = str(source_uri or "").strip()[:600]
    clean_label = str(source_label or "").strip()[:260]
    # Academic provenance redline: non-literature internal crystals MUST NOT carry a citation_key.
    clean_cite = (
        str(citation_key or "").strip()[:120]
        if clean_source_kind == "literature_quote"
        else ""
    )
    clean_supersedes = str(supersedes_id or "").strip()[:64]
    tag_list = _clean_tags(tags)
    content_sha256 = compute_crystal_content_sha256(
        title=clean_title,
        content=clean_content,
        evidence_quote=clean_quote,
        source_kind=clean_source_kind,
        citation_key=clean_cite,
        source_uri=clean_uri,
        source_label=clean_label,
    )
    verified_hash = content_sha256 if clean_status == "verified" else ""
    now = _now()
    cid = f"cry_{uuid.uuid4().hex[:14]}"

    with storage.get_conn() as conn:
        init_crystals_table(conn)
        if clean_supersedes:
            old_row = conn.execute(
                "SELECT id, project_id, scope, status, pinned FROM research_crystals WHERE id = ?",
                (clean_supersedes,),
            ).fetchone()
            if not old_row:
                raise LookupError(f"要取代的旧科研结晶不存在：{clean_supersedes}")
            if old_row["project_id"] != pid and old_row["scope"] != "global":
                raise ValueError("不能跨项目取代其他项目的科研结晶。")
            # Only supersede the older crystal once the replacement itself is verified.
            if clean_status == "verified":
                conn.execute(
                    "UPDATE research_crystals SET status = 'superseded', pinned = 0, updated_at = ? WHERE id = ?",
                    (now, clean_supersedes),
                )
        conn.execute(
            """
            INSERT INTO research_crystals (
                id, project_id, scope, crystal_type, status, source_kind,
                title, content, evidence_quote, source_uri, source_label,
                citation_key, supersedes_id, tags_json, pinned, auto_recall,
                usage_count, content_sha256, verified_content_hash,
                verification_invalidated_reason, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?, ?, '', ?, ?)
            """,
            (
                cid,
                pid,
                clean_scope,
                clean_type,
                clean_status,
                clean_source_kind,
                clean_title,
                clean_content,
                clean_quote,
                clean_uri,
                clean_label,
                clean_cite,
                clean_supersedes,
                json.dumps(tag_list, ensure_ascii=False),
                1 if (pinned and clean_status != "superseded") else 0,
                1 if auto_recall else 0,
                content_sha256,
                verified_hash,
                now,
                now,
            ),
        )
        row = conn.execute("SELECT * FROM research_crystals WHERE id = ?", (cid,)).fetchone()
        created = _crystal_dict(row)
        assert created is not None
        return created


def get_crystal(crystal_id: str) -> dict[str, Any] | None:
    cid = str(crystal_id or "").strip()
    if not cid:
        return None
    with storage.get_conn() as conn:
        init_crystals_table(conn)
        row = conn.execute("SELECT * FROM research_crystals WHERE id = ?", (cid,)).fetchone()
        return _crystal_dict(row)


def list_crystals(
    *,
    project_id: str | None = None,
    scope: str | None = None,
    crystal_type: str | None = None,
    status: str | None = None,
    q: str = "",
    pinned_only: bool = False,
    include_global: bool = True,
    limit: int = 200,
) -> list[dict[str, Any]]:
    clauses: list[str] = []
    params: list[Any] = []

    clean_scope = str(scope or "").strip().lower()
    if clean_scope and clean_scope != "all":
        _validate_enum(clean_scope, VALID_SCOPES, "scope")
        clauses.append("scope = ?")
        params.append(clean_scope)

    pid = str(project_id or "").strip()
    if pid and pid != "all":
        if clean_scope == "global":
            pass
        elif clean_scope == "project" or not include_global:
            clauses.append("project_id = ?")
            params.append(pid)
        else:
            clauses.append("(project_id = ? OR scope = 'global')")
            params.append(pid)

    clean_type = str(crystal_type or "").strip().lower()
    if clean_type and clean_type != "all":
        _validate_enum(clean_type, VALID_CRYSTAL_TYPES, "crystal_type")
        clauses.append("crystal_type = ?")
        params.append(clean_type)

    clean_status = str(status or "").strip().lower()
    if clean_status and clean_status != "all":
        _validate_enum(clean_status, VALID_STATUSES, "status")
        clauses.append("status = ?")
        params.append(clean_status)

    if pinned_only:
        clauses.append("pinned = 1")

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    safe_limit = max(1, min(500, int(limit)))
    params.append(safe_limit)

    with storage.get_conn() as conn:
        init_crystals_table(conn)
        rows = conn.execute(
            f"""
            SELECT * FROM research_crystals
            {where}
            ORDER BY pinned DESC,
                     CASE status WHEN 'verified' THEN 0 WHEN 'candidate' THEN 1 ELSE 2 END ASC,
                     updated_at DESC
            LIMIT ?
            """,
            params,
        ).fetchall()

    items = [c for r in rows if (c := _crystal_dict(r)) is not None]
    needle = str(q or "").strip().lower()
    if needle:
        tokens = [tok for tok in re.split(r"\s+", needle) if tok]
        filtered: list[dict[str, Any]] = []
        for item in items:
            haystack = " ".join(
                [
                    str(item.get("title") or ""),
                    str(item.get("content") or ""),
                    str(item.get("evidence_quote") or ""),
                    str(item.get("source_label") or ""),
                    str(item.get("citation_key") or ""),
                    " ".join(str(t) for t in (item.get("tags") or [])),
                ]
            ).lower()
            if needle in haystack or all(tok in haystack for tok in tokens):
                filtered.append(item)
        items = filtered
    return items


def update_crystal(
    crystal_id: str,
    *,
    expected_project_id: str | None = None,
    reverify_confirmed: bool = False,
    **fields: Any,
) -> dict[str, Any] | None:
    """Update mutable fields on a crystal with version-bound verification invalidation.

    Hard rule: Modifying scientific content of a ``verified`` crystal automatically
    downgrades it to ``candidate``, clears ``verified_content_hash``, and sets
    ``verification_invalidated_reason='content_modified'`` unless ``reverify_confirmed=True``
    is explicitly provided alongside ``status='verified'``.
    """
    cid = str(crystal_id or "").strip()
    if not cid:
        return None
    if "reverify_confirmed" in fields:
        reverify_confirmed = bool(fields.pop("reverify_confirmed"))

    notify_stale_sha: str | None = None
    notify_stale_reason: str = ""

    with storage.get_conn() as conn:
        init_crystals_table(conn)
        existing_row = conn.execute("SELECT * FROM research_crystals WHERE id = ?", (cid,)).fetchone()
        if not existing_row:
            return None
        existing = _crystal_dict(existing_row)
        assert existing is not None

        exp_pid = str(expected_project_id or "").strip()
        if exp_pid and exp_pid != "all":
            if existing["project_id"] != exp_pid and existing["scope"] != "global":
                raise PermissionError("无权修改其他项目的科研结晶。")

        updates: list[str] = []
        params: list[Any] = []
        now = _now()

        next_title = existing["title"]
        next_content = existing["content"]
        next_quote = existing["evidence_quote"]
        next_uri = existing["source_uri"]
        next_label = existing["source_label"]

        if "title" in fields and fields["title"] is not None:
            t = str(fields["title"]).strip()[:260]
            if not t:
                raise ValueError("科研结晶标题不能为空。")
            next_title = t
            updates.append("title = ?")
            params.append(t)
        if "content" in fields and fields["content"] is not None:
            next_content = str(fields["content"]).strip()[:12000]
            updates.append("content = ?")
            params.append(next_content)
        if "evidence_quote" in fields and fields["evidence_quote"] is not None:
            next_quote = str(fields["evidence_quote"]).strip()[:4000]
            updates.append("evidence_quote = ?")
            params.append(next_quote)
        if "source_uri" in fields and fields["source_uri"] is not None:
            next_uri = str(fields["source_uri"]).strip()[:600]
            updates.append("source_uri = ?")
            params.append(next_uri)
        if "source_label" in fields and fields["source_label"] is not None:
            next_label = str(fields["source_label"]).strip()[:260]
            updates.append("source_label = ?")
            params.append(next_label)
        if "scope" in fields and fields["scope"] is not None:
            updates.append("scope = ?")
            params.append(_validate_enum(fields["scope"], VALID_SCOPES, "scope"))
        if "crystal_type" in fields and fields["crystal_type"] is not None:
            updates.append("crystal_type = ?")
            params.append(_validate_enum(fields["crystal_type"], VALID_CRYSTAL_TYPES, "crystal_type"))

        next_source_kind = existing["source_kind"]
        if "source_kind" in fields and fields["source_kind"] is not None:
            next_source_kind = _validate_enum(fields["source_kind"], VALID_SOURCE_KINDS, "source_kind")
            updates.append("source_kind = ?")
            params.append(next_source_kind)

        # Academic provenance redline: non-literature crystals MUST NOT retain or acquire a citation_key.
        next_cite = existing["citation_key"]
        if next_source_kind != "literature_quote":
            next_cite = ""
            if ("citation_key" in fields and fields["citation_key"] is not None) or existing.get("citation_key"):
                updates.append("citation_key = ?")
                params.append("")
        elif "citation_key" in fields and fields["citation_key"] is not None:
            next_cite = str(fields["citation_key"]).strip()[:120]
            updates.append("citation_key = ?")
            params.append(next_cite)

        requested_status: str | None = None
        if "status" in fields and fields["status"] is not None:
            requested_status = _validate_enum(fields["status"], VALID_STATUSES, "status")

        existing_hash = existing["content_sha256"]
        effective_verified_hash = (
            existing["verified_content_hash"]
            or (existing_hash if existing["status"] == "verified" else "")
        )
        new_hash = compute_crystal_content_sha256(
            title=next_title,
            content=next_content,
            evidence_quote=next_quote,
            source_kind=next_source_kind,
            citation_key=next_cite,
            source_uri=next_uri,
            source_label=next_label,
        )

        next_status = requested_status if requested_status is not None else existing["status"]
        next_verified_hash = existing["verified_content_hash"]
        next_invalidated_reason = existing["verification_invalidated_reason"]
        invalidated_now = False

        if existing["status"] == "verified" and new_hash != effective_verified_hash:
            if reverify_confirmed and requested_status == "verified":
                next_status = "verified"
                next_verified_hash = new_hash
                next_invalidated_reason = ""
            else:
                next_status = "candidate"
                next_verified_hash = ""
                next_invalidated_reason = "content_modified"
                invalidated_now = True
        elif next_status == "verified":
            next_verified_hash = new_hash
            next_invalidated_reason = ""
        elif requested_status == "candidate" and existing["status"] == "verified":
            next_verified_hash = ""

        if requested_status is not None or next_status != existing["status"]:
            updates.append("status = ?")
            params.append(next_status)
            if next_status == "superseded" and "pinned" not in fields:
                updates.append("pinned = 0")

        effective_supersedes = str(existing.get("supersedes_id") or "").strip()
        if "supersedes_id" in fields and fields["supersedes_id"] is not None:
            sup_id = str(fields["supersedes_id"]).strip()[:64]
            if sup_id == cid:
                raise ValueError("科研结晶不能取代自身。")
            if sup_id:
                target_old = conn.execute(
                    "SELECT id, project_id, scope, status, pinned FROM research_crystals WHERE id = ?",
                    (sup_id,),
                ).fetchone()
                if not target_old:
                    raise LookupError(f"要取代的旧科研结晶不存在：{sup_id}")
                if target_old["project_id"] != existing["project_id"] and target_old["scope"] != "global":
                    raise ValueError("不能跨项目取代其他项目的科研结晶。")
            updates.append("supersedes_id = ?")
            params.append(sup_id)
            effective_supersedes = sup_id

        # Only supersede the referenced old crystal once this crystal reaches verified status.
        if next_status == "verified" and effective_supersedes:
            target_old = conn.execute(
                "SELECT id, project_id, scope, status, pinned FROM research_crystals WHERE id = ?",
                (effective_supersedes,),
            ).fetchone()
            if target_old:
                if target_old["project_id"] != existing["project_id"] and target_old["scope"] != "global":
                    raise ValueError("不能跨项目取代其他项目的科研结晶。")
                if target_old["status"] != "superseded" or int(target_old["pinned"] or 0) != 0:
                    conn.execute(
                        "UPDATE research_crystals SET status = 'superseded', pinned = 0, updated_at = ? WHERE id = ?",
                        (now, effective_supersedes),
                    )

        if "tags" in fields and fields["tags"] is not None:
            updates.append("tags_json = ?")
            params.append(json.dumps(_clean_tags(fields["tags"]), ensure_ascii=False))
        if "pinned" in fields and fields["pinned"] is not None:
            pin_val = bool(fields["pinned"])
            if pin_val and next_status == "superseded":
                pin_val = False
            updates.append("pinned = ?")
            params.append(1 if pin_val else 0)
        if "auto_recall" in fields and fields["auto_recall"] is not None:
            updates.append("auto_recall = ?")
            params.append(1 if bool(fields["auto_recall"]) else 0)

        if not updates:
            return existing

        updates.extend(
            [
                "content_sha256 = ?",
                "verified_content_hash = ?",
                "verification_invalidated_reason = ?",
                "updated_at = ?",
            ]
        )
        params.extend([new_hash, next_verified_hash, next_invalidated_reason, now, cid])
        conn.execute(f"UPDATE research_crystals SET {', '.join(updates)} WHERE id = ?", params)
        row = conn.execute("SELECT * FROM research_crystals WHERE id = ?", (cid,)).fetchone()
        updated = _crystal_dict(row)
        if updated is not None and invalidated_now:
            updated["verification_invalidated"] = True
            updated["verification_invalidated_reason"] = "content_modified"
        if new_hash != existing_hash or invalidated_now or next_status == "superseded":
            notify_stale_sha = new_hash
            notify_stale_reason = (
                "content_modified"
                if invalidated_now or new_hash != existing_hash
                else "crystal_superseded"
            )

    if notify_stale_sha is not None:
        try:
            from .db import analysis_lineage

            analysis_lineage.mark_dependents_stale(
                source_kind="crystal",
                source_id=cid,
                current_sha256=notify_stale_sha,
                reason=notify_stale_reason,
            )
        except Exception as exc:
            logger.warning("Failed to mark crystal %s dependents stale: %s", cid, exc)

    return updated


def delete_crystal(crystal_id: str, *, expected_project_id: str | None = None) -> bool:
    cid = str(crystal_id or "").strip()
    if not cid:
        return False
    with storage.get_conn() as conn:
        init_crystals_table(conn)
        row = conn.execute(
            "SELECT id, project_id, scope FROM research_crystals WHERE id = ?",
            (cid,),
        ).fetchone()
        if not row:
            return False
        exp_pid = str(expected_project_id or "").strip()
        if exp_pid and exp_pid != "all":
            if row["project_id"] != exp_pid and row["scope"] != "global":
                raise PermissionError("无权删除其他项目的科研结晶。")
        cur = conn.execute("DELETE FROM research_crystals WHERE id = ?", (cid,))
        return cur.rowcount > 0


def _score_crystal_relevance(crystal: dict[str, Any], query: str) -> float:
    q = str(query or "").strip().lower()
    if not q:
        return 0.0
    title = str(crystal.get("title") or "").lower()
    content = str(crystal.get("content") or "").lower()
    quote = str(crystal.get("evidence_quote") or "").lower()
    tags = " ".join(str(t) for t in (crystal.get("tags") or [])).lower()
    cite = str(crystal.get("citation_key") or "").lower()

    score = 0.0
    if q in title:
        score += 10.0
    if q in tags or (cite and q in cite):
        score += 6.0
    if q in content:
        score += 5.0
    if q in quote:
        score += 3.0

    # Tokenize English words/numbers and CJK bigrams/unigrams
    tokens = re.findall(r"[a-z0-9_]{2,}|[\u4e00-\u9fff]{2}|[\u4e00-\u9fff]", q)
    if tokens:
        seen_toks = set(tokens)
        for tok in seen_toks:
            if tok in title:
                score += 2.5
            elif tok in tags:
                score += 1.8
            elif tok in content:
                score += 1.2
            elif tok in quote:
                score += 0.8
    return round(score, 4)


def recall_crystals(
    project_id: str = "default",
    *,
    q: str = "",
    limit: int = 8,
    increment_usage: bool = False,
    crystal_type: str | None = None,
) -> list[dict[str, Any]]:
    """Recall ONLY `status='verified'` AND `auto_recall=1` crystals for agent context.

    Ranked by pinned status first, then keyword relevance, usage count, and recency.
    """
    pid = str(project_id or "default").strip() or "default"
    safe_limit = max(1, min(50, int(limit)))

    clauses = ["status = 'verified'", "auto_recall = 1", "(project_id = ? OR scope = 'global')"]
    params: list[Any] = [pid]
    clean_type = str(crystal_type or "").strip().lower()
    if clean_type and clean_type != "all":
        _validate_enum(clean_type, VALID_CRYSTAL_TYPES, "crystal_type")
        clauses.append("crystal_type = ?")
        params.append(clean_type)

    with storage.get_conn() as conn:
        init_crystals_table(conn)
        rows = conn.execute(
            f"""
            SELECT * FROM research_crystals
            WHERE {' AND '.join(clauses)}
            ORDER BY pinned DESC, usage_count DESC, updated_at DESC
            LIMIT 250
            """,
            params,
        ).fetchall()

        candidates = [c for r in rows if (c := _crystal_dict(r)) is not None]
        query_text = str(q or "").strip()
        scored: list[tuple[tuple[int, float, int, float], dict[str, Any]]] = []
        for item in candidates:
            rel = _score_crystal_relevance(item, query_text)
            if query_text and not item["pinned"] and rel <= 0.0:
                continue
            rank_key = (
                1 if item["pinned"] else 0,
                rel,
                int(item.get("usage_count") or 0),
                float(item.get("updated_at") or 0.0),
            )
            scored.append((rank_key, {**item, "relevance_score": rel}))

        scored.sort(key=lambda pair: pair[0], reverse=True)
        selected = [item for _, item in scored[:safe_limit]]

        if increment_usage and selected:
            ids = [item["id"] for item in selected]
            placeholders = ",".join("?" for _ in ids)
            conn.execute(
                f"UPDATE research_crystals SET usage_count = usage_count + 1 WHERE id IN ({placeholders})",
                ids,
            )
            for item in selected:
                item["usage_count"] = int(item.get("usage_count") or 0) + 1

        return selected


def bridge_from_knowledge_card(
    card_id: str,
    *,
    scope: str = "project",
    pinned: bool | None = None,
    auto_recall: bool = True,
    crystal_type_override: str | None = None,
    expected_project_id: str | None = None,
) -> dict[str, Any]:
    """Bridge an existing `knowledge_cards` record into `research_crystals` without mutating the source card.

    Academic rigor guarantees:
    - Inherits confirmed/active review state (`verified` ONLY when `project_hub.is_confirmed_active_card(card)` is True;
      otherwise lands as `candidate` requiring explicit human verification).
    - Populates `citation_key` ONLY when `source_kind == 'literature_quote'` and a real project literature library
      entry matches the card's DOI and carries an actual `bibtex_key`; NEVER fabricates a citation key.
    """
    from .agents import project_hub

    card = storage.get_knowledge_card(card_id)
    if not card:
        raise LookupError(f"找不到知识卡片：{card_id}")

    pid = str(card.get("project_id") or "default")
    exp_pid = str(expected_project_id or "").strip()
    if exp_pid and exp_pid != "all" and pid != exp_pid:
        raise PermissionError("无权跨项目桥接其他项目的知识卡片。")

    card_type = str(card.get("card_type") or "")
    source_type = str(card.get("source_type") or "")
    default_type_map = {
        "verified_finding": "insight",
        "literature_evidence": "literature_note",
        "failure_lesson": "pitfall",
        "method_decision": "protocol",
    }
    crystal_type = crystal_type_override or default_type_map.get(card_type, "insight")

    if card_type == "literature_evidence":
        source_kind = "literature_quote"
    elif card_type == "verified_finding" and source_type in {"mission", "conversation", "cli_agent"}:
        source_kind = "repro_verification"
    elif source_type == "paper_figure":
        source_kind = "figure_artifact"
    else:
        source_kind = "research_note"

    is_confirmed = project_hub.is_confirmed_active_card(card)
    status = "verified" if is_confirmed else "candidate"

    citation_key = ""
    raw_doi = _normalize_doi(str(card.get("doi_or_ref") or ""))
    if source_kind == "literature_quote" and raw_doi:
        for paper in storage.list_project_papers(pid, limit=500):
            paper_doi = _normalize_doi(str(paper.get("doi") or ""))
            if paper_doi and paper_doi == raw_doi:
                real_key = str(paper.get("bibtex_key") or "").strip()
                if real_key:
                    citation_key = real_key
                break

    content_parts = [str(card.get("summary") or "").strip()]
    if card.get("avoid_rule"):
        content_parts.append(f"避坑约束：{str(card['avoid_rule']).strip()}")
    if card.get("doi_or_ref"):
        content_parts.append(f"参考标识：{str(card['doi_or_ref']).strip()}")
    content = "\n".join(p for p in content_parts if p)

    tags = list(card.get("tags") or [])
    if "from-knowledge-card" not in tags:
        tags.append("from-knowledge-card")

    return create_crystal(
        project_id=pid,
        scope=scope or "project",
        crystal_type=crystal_type,
        status=status,
        source_kind=source_kind,
        title=str(card.get("title") or "知识卡结晶"),
        content=content,
        evidence_quote=str(card.get("evidence") or ""),
        source_uri=f"probelab://knowledge/{card['id']}",
        source_label=str(card.get("source_label") or card.get("source_type") or "知识代谢卡片"),
        citation_key=citation_key,
        tags=tags,
        pinned=bool(card.get("pinned")) if pinned is None else bool(pinned),
        auto_recall=auto_recall,
    )


def summarize_crystals(crystals: list[dict[str, Any]]) -> dict[str, int]:
    return {
        "total": len(crystals),
        "verified": sum(1 for c in crystals if c.get("status") == "verified"),
        "candidate": sum(1 for c in crystals if c.get("status") == "candidate"),
        "superseded": sum(1 for c in crystals if c.get("status") == "superseded"),
        "pinned": sum(1 for c in crystals if c.get("pinned")),
        "auto_recall_active": sum(
            1 for c in crystals if c.get("status") == "verified" and c.get("auto_recall")
        ),
    }
