"""Round 7: Auditable multi-paper comparison matrix engine.

Reuses existing `literature_matrices` SQLite table and `lit_library` provenance
machinery while adding:
- 4 disciplinary column presets (preserving the default 5-column layout)
- Cell-level human revision & verification while preserving original AI values and quotes
- Incremental paper appending without losing existing verified cells
- UTF-8 BOM CSV, Markdown, and LaTeX `booktabs` export with full escaping & audit notes
"""
from __future__ import annotations

import asyncio
from contextlib import contextmanager
import csv
import io
import json
import re
import sqlite3
import time
from typing import Any, Callable, Iterator

from .. import storage
from . import lit_library

MATRIX_PRESETS: list[dict[str, Any]] = [
    {
        "id": "general_empirical",
        "discipline": "general",
        "name": "通用实证研究（默认 5 列）",
        "label": "通用实证研究（默认 5 列）",
        "description": "适用于跨学科通用实证与综述对比，与默认 5 列模板 100% 兼容。",
        "columns": list(lit_library.DEFAULT_MATRIX_COLUMNS),
        "is_default": True,
    },
    {
        "id": "materials_catalysis",
        "discipline": "materials",
        "name": "材料与催化表征",
        "label": "材料与催化表征",
        "description": "面向电催化、光催化、能源材料与化学工程文献，聚焦活性位点、表征与性能指标。",
        "columns": [
            "催化体系/活性位点",
            "合成与调控策略",
            "原位/离位表征手段",
            "关键催化性能与稳定性",
            "反应机理与局限性",
        ],
        "is_default": False,
    },
    {
        "id": "ai_ml_benchmark",
        "discipline": "ai_ml",
        "name": "AI 与机器学习基准",
        "label": "AI 与机器学习基准",
        "description": "面向算法、大模型与科学计算论文，聚焦基准数据集、架构创新、算力与 SOTA 对比。",
        "columns": [
            "任务与基准数据集",
            "模型架构与核心方法",
            "训练规模与计算开销",
            "核心指标与 SOTA 对比",
            "消融结论与局限性",
        ],
        "is_default": False,
    },
    {
        "id": "biomedical_clinical",
        "discipline": "biomedical",
        "name": "生物与临床实验",
        "label": "生物与临床实验",
        "description": "面向医学、生命科学与临床试验文献，聚焦队列设计、干预对照、终点指标与偏倚风险。",
        "columns": [
            "研究对象与样本队列",
            "干预方案与对照设计",
            "检测终点与生物标志物",
            "主要效应量与统计显著性",
            "偏倚风险与局限性",
        ],
        "is_default": False,
    },
]

_LATEX_ESCAPES = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
    "<": r"$<$",
    ">": r"$>$",
}


_CSV_NUMERIC_RE = re.compile(r"^[+-]?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?$")
_CSV_FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")


def _sanitize_single_line(val: Any) -> str:
    """Strip newlines and ASCII/Unicode control characters so output stays strictly on one line."""
    return re.sub(r"[\r\n\x00-\x1f\x7f\u2028\u2029]+", " ", str(val if val is not None else "")).strip()


def _sanitize_csv_cell(val: Any) -> str:
    """Defend against CSV formula injection (CWE-1236) while preserving valid numeric literals."""
    s = str(val if val is not None else "")
    if not s:
        return s
    stripped = s.strip()
    if _CSV_NUMERIC_RE.fullmatch(stripped):
        return s
    if s[0] in _CSV_FORMULA_PREFIXES or (stripped and stripped[0] in _CSV_FORMULA_PREFIXES):
        return "'" + s
    return s


@contextmanager
def _immediate_tx() -> Iterator[sqlite3.Connection]:
    """Open an explicit SQLite BEGIN IMMEDIATE transaction for race-free read-modify-write."""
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
        conn.execute("PRAGMA foreign_keys=ON;")
        conn.execute("BEGIN IMMEDIATE")
        yield conn
        conn.execute("COMMIT")
    except Exception:
        try:
            conn.execute("ROLLBACK")
        except Exception:
            pass
        raise
    finally:
        conn.close()


def escape_latex(text: Any) -> str:
    raw = str(text or "")
    out: list[str] = []
    for ch in raw:
        if ch in _LATEX_ESCAPES:
            out.append(_LATEX_ESCAPES[ch])
        elif ch in ("\n", "\r"):
            out.append(" ")
        else:
            out.append(ch)
    return re.sub(r"\s+", " ", "".join(out)).strip()


def get_matrix_presets() -> list[dict[str, Any]]:
    return [dict(p, columns=list(p["columns"])) for p in MATRIX_PRESETS]


def get_matrix(project_id: str, matrix_id: str) -> dict[str, Any] | None:
    mid = str(matrix_id or "").strip()
    pid = str(project_id or "").strip()
    if not mid or not pid:
        return None
    with storage.get_conn() as conn:
        row = conn.execute(
            "SELECT * FROM literature_matrices WHERE id = ? AND project_id = ?",
            (mid, pid),
        ).fetchone()
    raw = storage._matrix_dict(row)
    if not raw:
        return None
    return lit_library.enrich_matrix(pid, raw)


def _recompute_summary(columns: list[str], rows: list[dict[str, Any]]) -> dict[str, int]:
    total = verified = human_verified = quote_verified = fulltext = abstract = flagged = 0
    for row in rows:
        cells = row.get("cells") if isinstance(row.get("cells"), dict) else {}
        for col in columns:
            cell = cells.get(col) if isinstance(cells.get(col), dict) else {}
            total += 1
            qv = bool(cell.get("quote_verified"))
            hv = bool(cell.get("verified")) or bool(cell.get("human_verified"))
            if qv:
                quote_verified += 1
            if hv:
                human_verified += 1
            if qv or hv:
                verified += 1
            scope = str(cell.get("source_scope") or "")
            if scope == "fulltext" and qv:
                fulltext += 1
            elif scope == "abstract" and qv:
                abstract += 1
            if str(cell.get("flag_note") or "").strip():
                flagged += 1
    return {
        "total": total,
        "verified": verified,
        "unverified": max(0, total - verified),
        "human_verified": human_verified,
        "quote_verified": quote_verified,
        "flagged": flagged,
        "fulltext": fulltext,
        "abstract": abstract,
    }


def _persist_matrix(
    project_id: str,
    matrix_id: str,
    *,
    rows: list[dict[str, Any]],
    summary: dict[str, Any],
    extraction_mode: str | None = None,
) -> dict[str, Any]:
    with storage.get_conn() as conn:
        if extraction_mode is not None:
            conn.execute(
                """
                UPDATE literature_matrices
                SET rows_json = ?, verification_summary_json = ?, extraction_mode = ?
                WHERE id = ? AND project_id = ?
                """,
                (
                    json.dumps(rows, ensure_ascii=False),
                    json.dumps(summary, ensure_ascii=False),
                    extraction_mode,
                    matrix_id,
                    project_id,
                ),
            )
        else:
            conn.execute(
                """
                UPDATE literature_matrices
                SET rows_json = ?, verification_summary_json = ?
                WHERE id = ? AND project_id = ?
                """,
                (
                    json.dumps(rows, ensure_ascii=False),
                    json.dumps(summary, ensure_ascii=False),
                    matrix_id,
                    project_id,
                ),
            )
        row = conn.execute(
            "SELECT * FROM literature_matrices WHERE id = ? AND project_id = ?",
            (matrix_id, project_id),
        ).fetchone()
    raw = storage._matrix_dict(row)
    assert raw is not None
    return lit_library.enrich_matrix(project_id, raw)


def update_matrix_cells(
    project_id: str,
    matrix_id: str,
    updates: list[dict[str, Any]],
) -> dict[str, Any]:
    """Apply cell-level human edits / verification flags while preserving provenance & original_value."""
    mid = str(matrix_id or "").strip()
    pid = str(project_id or "").strip()
    if not mid or not pid:
        raise LookupError("找不到该文献对比矩阵。")
    if not updates:
        raise ValueError("请提供至少一条单元格修订项。")

    now = time.time()
    updated_cells: list[dict[str, Any]] = []

    with _immediate_tx() as conn:
        row_db = conn.execute(
            "SELECT * FROM literature_matrices WHERE id = ? AND project_id = ?",
            (mid, pid),
        ).fetchone()
        raw = storage._matrix_dict(row_db)
        if not raw:
            raise LookupError("找不到该文献对比矩阵。")

        columns = [str(c) for c in (raw.get("columns") or [])]
        col_set = set(columns)
        rows = [dict(r) for r in (raw.get("rows") or [])]
        rows_by_paper = {str(r.get("paper_id") or ""): r for r in rows}

        for upd in updates:
            if not isinstance(upd, dict):
                raise ValueError("单元格修订项必须是对象。")
            paper_id = str(upd.get("paper_id") or "").strip()
            column = str(upd.get("column") or "").strip()
            if not paper_id or paper_id not in rows_by_paper:
                raise LookupError(f"矩阵中找不到论文行：{paper_id}")
            if not column or column not in col_set:
                raise ValueError(f"矩阵中不存在列：{column}")

            row = rows_by_paper[paper_id]
            cells = dict(row.get("cells") or {})
            existing_cell = dict(cells.get(column) or {})

            # Preserve original_value on first manual edit; only mark human_edited when value actually changes.
            if "value" in upd and upd["value"] is not None:
                new_val = str(upd["value"]).strip()
                old_val = str(existing_cell.get("value") or "")
                if new_val != old_val:
                    if "original_value" not in existing_cell:
                        existing_cell["original_value"] = old_val
                    existing_cell["value"] = new_val
                    existing_cell["human_edited"] = True
                else:
                    existing_cell.setdefault("value", old_val)

            # Preserve existing source_quote / exact_quote and page_number provenance
            existing_quote = str(
                existing_cell.get("source_quote") or existing_cell.get("exact_quote") or ""
            )
            if "source_quote" in upd and upd["source_quote"] is not None and not existing_quote:
                existing_quote = str(upd["source_quote"]).strip()
            if "exact_quote" in upd and upd["exact_quote"] is not None and not existing_quote:
                existing_quote = str(upd["exact_quote"]).strip()
            existing_cell["exact_quote"] = existing_quote
            existing_cell["source_quote"] = existing_quote

            if "page_number" in upd and upd["page_number"] is not None and existing_cell.get("page_number") is None:
                try:
                    existing_cell["page_number"] = int(upd["page_number"])
                except (TypeError, ValueError):
                    pass
            else:
                existing_cell.setdefault("page_number", None)

            if "verified" in upd and upd["verified"] is not None:
                vflag = bool(upd["verified"])
                existing_cell["verified"] = vflag
                existing_cell["human_verified"] = vflag
                existing_cell["manual_verified"] = vflag

            note_val = upd.get("flag_note")
            if note_val is None and "note" in upd:
                note_val = upd.get("note")
            if note_val is not None:
                clean_note = _sanitize_single_line(note_val)[:400]
                existing_cell["flag_note"] = clean_note
                existing_cell["note"] = clean_note
            else:
                existing_cell.setdefault("flag_note", "")

            existing_cell["edited_at"] = now
            cells[column] = existing_cell
            row["cells"] = cells
            updated_cells.append(
                {"paper_id": paper_id, "column": column, "cell": existing_cell}
            )

        summary = _recompute_summary(columns, rows)
        conn.execute(
            """
            UPDATE literature_matrices
            SET rows_json = ?, verification_summary_json = ?
            WHERE id = ? AND project_id = ?
            """,
            (
                json.dumps(rows, ensure_ascii=False),
                json.dumps(summary, ensure_ascii=False),
                mid,
                pid,
            ),
        )
        saved_row = conn.execute(
            "SELECT * FROM literature_matrices WHERE id = ? AND project_id = ?",
            (mid, pid),
        ).fetchone()
        saved_raw = storage._matrix_dict(saved_row)
        assert saved_raw is not None

    saved = lit_library.enrich_matrix(pid, saved_raw)
    return {
        "ok": True,
        "matrix": saved,
        "cell": updated_cells[0]["cell"] if len(updated_cells) == 1 else None,
        "updated_count": len(updated_cells),
        "updated_cells": updated_cells,
    }


async def append_papers_to_matrix(
    project_id: str,
    matrix_id: str,
    paper_ids: list[str],
    *,
    llm_fn: Callable[[str], Any] | None = None,
) -> dict[str, Any]:
    """Incrementally append newly selected papers to an existing matrix without altering existing rows."""
    matrix = get_matrix(project_id, matrix_id)
    if not matrix:
        raise LookupError("找不到该文献对比矩阵。")

    requested = [str(pid).strip() for pid in (paper_ids or []) if str(pid).strip()]
    if not requested:
        raise ValueError("请至少选择一篇待追加的论文。")

    columns = [str(c) for c in (matrix.get("columns") or [])] or list(lit_library.DEFAULT_MATRIX_COLUMNS)
    existing_rows = [dict(r) for r in (matrix.get("rows") or [])]
    existing_ids = {str(r.get("paper_id") or "") for r in existing_rows}

    new_papers: list[dict[str, Any]] = []
    skipped_ids: list[str] = []
    missing_ids: list[str] = []
    seen_req: set[str] = set()
    for pid in requested:
        if pid in seen_req:
            continue
        seen_req.add(pid)
        if pid in existing_ids:
            skipped_ids.append(pid)
            continue
        paper = storage.get_project_paper(project_id, pid)
        if not paper:
            missing_ids.append(pid)
            continue
        new_papers.append(paper)

    if not new_papers:
        if missing_ids and not skipped_ids:
            raise LookupError(f"项目文献库中找不到指定论文：{', '.join(missing_ids)}")
        return {
            "ok": True,
            "matrix": matrix,
            "added": 0,
            "added_paper_ids": [],
            "skipped_paper_ids": skipped_ids,
            "missing_paper_ids": missing_ids,
            "extraction_mode": str(matrix.get("extraction_mode") or "rcs_verified"),
            "requires_model": False,
        }

    active_llm = llm_fn
    if active_llm is None:
        active_llm = lambda prompt: lit_library._configured_llm(project_id, prompt)

    sem = asyncio.Semaphore(lit_library.MATRIX_MAP_CONCURRENCY)

    async def _map_one(paper: dict[str, Any]) -> tuple[dict[str, Any], str]:
        selected_chunks = lit_library._select_paper_chunks_for_matrix(project_id, paper["id"], columns)
        paper_prompt = "\n".join(
            [
                "请基于下面单篇论文的召回原文分块抽取结构化对比列值。严禁凭标题补写；每个单元格必须包含 value、page_number、exact_quote。",
                '请只返回 JSON：{"paper_id": "...", "cells": {"列名": {"value": "...", "page_number": 2, "exact_quote": "原文逐字摘录"}}}。',
                f"目标列：{json.dumps(columns, ensure_ascii=False)}",
                f"paper_id={paper['id']} title={paper['title']} year={paper.get('year') or ''} abstract={str(paper.get('abstract') or '')[:1200]}",
                "chunks=" + json.dumps(selected_chunks, ensure_ascii=False),
            ]
        )
        async with sem:
            raw_resp = await lit_library._invoke_llm(active_llm, paper_prompt)
        return paper, raw_resp

    map_results = await asyncio.gather(*(_map_one(p) for p in new_papers))
    all_empty = all(not raw_resp for _, raw_resp in map_results)

    appended_rows: list[dict[str, Any]] = []
    for paper, raw_response in map_results:
        paper_id = paper["id"]
        parsed = lit_library._parse_json_response(raw_response, {}) if raw_response else {}
        source_cells = lit_library._extract_cells_from_map_response(parsed, paper_id, columns)
        chunks = storage.list_paper_chunks(project_id, paper_id)
        fallback_quote = ""
        fallback_page: int | None = None
        if chunks:
            fallback_quote = lit_library._clean_text(chunks[0].get("text"))[:180]
            fallback_page = int(chunks[0].get("page_number") or 0) or None
        elif paper.get("abstract"):
            fallback_quote = lit_library._clean_text(paper.get("abstract"))[:180]

        cells: dict[str, Any] = {}
        for col in columns:
            raw_cell = source_cells.get(col, {}) if isinstance(source_cells, dict) else {}
            if isinstance(raw_cell, str):
                raw_cell = {"value": raw_cell}
            if all_empty or not raw_cell:
                cell_dict: dict[str, Any] = {
                    "value": "（待人工补录/待模型抽取）" if all_empty else "",
                    "exact_quote": fallback_quote if all_empty else "",
                    "source_quote": fallback_quote if all_empty else "",
                    "page_number": fallback_page if all_empty else None,
                    "quote_verified": False,
                    "verified": False,
                    "match_score": 0.0,
                    "source_scope": "unverified",
                    "flag_note": "离线增量追加，待核验或补录" if all_empty else "",
                }
            else:
                verified_cell = lit_library.verify_cell_provenance(
                    project_id, paper_id, raw_cell if isinstance(raw_cell, dict) else {}
                )
                verified_cell["source_quote"] = str(verified_cell.get("exact_quote") or "")
                verified_cell.setdefault("verified", bool(verified_cell.get("quote_verified")))
                verified_cell.setdefault("flag_note", "")
                cell_dict = verified_cell
            cells[col] = cell_dict

        appended_rows.append(
            {
                "paper_id": paper_id,
                "title": str(paper.get("title") or "未命名文献"),
                "year": paper.get("year"),
                "doi": str(paper.get("doi") or ""),
                "fulltext_status": str(paper.get("fulltext_status") or "none"),
                "cells": cells,
            }
        )

    mid = str(matrix_id or "").strip()
    pid = str(project_id or "").strip()
    with _immediate_tx() as conn:
        latest_db = conn.execute(
            "SELECT * FROM literature_matrices WHERE id = ? AND project_id = ?",
            (mid, pid),
        ).fetchone()
        latest_raw = storage._matrix_dict(latest_db)
        if not latest_raw:
            raise LookupError("找不到该文献对比矩阵。")
        latest_columns = [str(c) for c in (latest_raw.get("columns") or [])] or columns
        latest_rows = [dict(r) for r in (latest_raw.get("rows") or [])]
        latest_ids = {str(r.get("paper_id") or "") for r in latest_rows}

        actually_added_rows: list[dict[str, Any]] = []
        actually_added_ids: list[str] = []
        for new_row in appended_rows:
            npid = str(new_row.get("paper_id") or "")
            if npid in latest_ids:
                if npid not in skipped_ids:
                    skipped_ids.append(npid)
                continue
            latest_ids.add(npid)
            actually_added_rows.append(new_row)
            actually_added_ids.append(npid)

        combined_rows = latest_rows + actually_added_rows
        summary = _recompute_summary(latest_columns, combined_rows)
        next_mode = (
            str(latest_raw.get("extraction_mode") or "rcs_verified")
            if not all_empty
            else (
                "partial_manual"
                if latest_rows
                else "requires_model"
            )
        )
        conn.execute(
            """
            UPDATE literature_matrices
            SET rows_json = ?, verification_summary_json = ?, extraction_mode = ?
            WHERE id = ? AND project_id = ?
            """,
            (
                json.dumps(combined_rows, ensure_ascii=False),
                json.dumps(summary, ensure_ascii=False),
                next_mode,
                mid,
                pid,
            ),
        )
        saved_row = conn.execute(
            "SELECT * FROM literature_matrices WHERE id = ? AND project_id = ?",
            (mid, pid),
        ).fetchone()
        saved_raw = storage._matrix_dict(saved_row)
        assert saved_raw is not None

    saved = lit_library.enrich_matrix(pid, saved_raw)
    return {
        "ok": True,
        "matrix": saved,
        "added": len(actually_added_ids),
        "added_paper_ids": actually_added_ids,
        "skipped_paper_ids": skipped_ids,
        "missing_paper_ids": missing_ids,
        "extraction_mode": next_mode,
        "requires_model": bool(all_empty),
    }


def _cell_is_verified(cell: dict[str, Any]) -> bool:
    return bool(cell.get("verified")) or bool(cell.get("human_verified")) or bool(cell.get("quote_verified"))


def _cell_is_low_confidence(cell: dict[str, Any]) -> bool:
    if bool(cell.get("verified")) or bool(cell.get("human_verified")):
        return False
    if not bool(cell.get("quote_verified")):
        return True
    try:
        score = float(cell.get("match_score") or 0.0)
    except (TypeError, ValueError):
        score = 0.0
    return score < 0.85


def export_matrix(project_id: str, matrix_id: str, fmt: str = "csv") -> tuple[str, str, str]:
    """Export matrix to UTF-8 BOM CSV, Markdown, or LaTeX booktabs.

    Returns (content_text, media_type, filename).
    """
    matrix = get_matrix(project_id, matrix_id)
    if not matrix:
        raise LookupError("找不到该文献对比矩阵。")

    kind = str(fmt or "csv").strip().lower()
    columns = [str(c) for c in (matrix.get("columns") or [])]
    rows = [r for r in (matrix.get("rows") or []) if isinstance(r, dict)]
    title = str(matrix.get("title") or "文献对比矩阵").strip()
    slug = re.sub(r"[^A-Za-z0-9_\-]+", "_", matrix_id).strip("_-") or "matrix"

    if kind == "csv":
        buf = io.StringIO(newline="")
        writer = csv.writer(buf)
        writer.writerow([_sanitize_csv_cell(h) for h in ("文献标题", "年份", "DOI", *columns)])
        for row in rows:
            cells = row.get("cells") if isinstance(row.get("cells"), dict) else {}
            vals = []
            for col in columns:
                cell = cells.get(col) if isinstance(cells.get(col), dict) else {}
                vals.append(_sanitize_csv_cell(cell.get("value") or ""))
            writer.writerow(
                [
                    _sanitize_csv_cell(row.get("title") or ""),
                    _sanitize_csv_cell(row.get("year") or ""),
                    _sanitize_csv_cell(row.get("doi") or ""),
                    *vals,
                ]
            )
        return "\ufeff" + buf.getvalue(), "text/csv; charset=utf-8", f"matrix_{slug}.csv"

    if kind in {"markdown", "md"}:
        def _md_cell(text: str) -> str:
            return _sanitize_single_line(re.sub(r"\s+", " ", str(text or ""))).replace("|", r"\|")

        headers = ["文献", "年份", *columns]
        lines = [
            f"### {_md_cell(title)}",
            "",
            "| " + " | ".join(_md_cell(h) for h in headers) + " |",
            "| " + " | ".join("---" for _ in headers) + " |",
        ]
        notes: list[str] = []
        for idx, row in enumerate(rows, 1):
            cells = row.get("cells") if isinstance(row.get("cells"), dict) else {}
            rendered_cols: list[str] = []
            for col in columns:
                cell = cells.get(col) if isinstance(cells.get(col), dict) else {}
                val = _md_cell(str(cell.get("value") or "—"))
                flag = _md_cell(str(cell.get("flag_note") or ""))
                if flag or _cell_is_low_confidence(cell):
                    val = f"{val} *(待核)*"
                    if flag:
                        notes.append(f"- 行 {idx}「{_md_cell(col)}」备注：{flag}")
                rendered_cols.append(val)
            lines.append(
                "| "
                + " | ".join(
                    [
                        _md_cell(str(row.get("title") or "未命名文献")),
                        _md_cell(str(row.get("year") or "n.d.")),
                        *rendered_cols,
                    ]
                )
                + " |"
            )
        if notes:
            lines.extend(["", "**核验备注**", *notes])
        return "\n".join(lines) + "\n", "text/markdown; charset=utf-8", f"matrix_{slug}.md"

    if kind in {"latex", "tex"}:
        headers = ["Study", "Year", *columns]
        col_spec = "ll" + "p{2.6cm}" * len(columns)
        latex_lines = [
            "% Requires \\usepackage{booktabs}",
            "\\begin{table}[htbp]",
            "  \\centering",
            f"  \\caption{{{escape_latex(title)}}}",
            f"  \\label{{tab:matrix_{slug}}}",
            f"  \\begin{{tabular}}{{{col_spec}}}",
            "    \\toprule",
            "    " + " & ".join(f"\\textbf{{{escape_latex(h)}}}" for h in headers) + r" \\",
            "    \\midrule",
        ]
        audit_comments: list[str] = []
        has_unverified = False
        for idx, row in enumerate(rows, 1):
            cells = row.get("cells") if isinstance(row.get("cells"), dict) else {}
            row_title = escape_latex(row.get("title") or "Untitled")
            row_year = escape_latex(row.get("year") or "n.d.")
            rendered_cols: list[str] = []
            for col in columns:
                cell = cells.get(col) if isinstance(cells.get(col), dict) else {}
                val_tex = escape_latex(cell.get("value") or "--")
                flag = str(cell.get("flag_note") or "").strip()
                low_conf = _cell_is_low_confidence(cell)
                if low_conf or flag:
                    has_unverified = True
                    val_tex = f"{val_tex}$^{{\\dagger}}$"
                    reason = flag or "low confidence / pending verification"
                    safe_col = _sanitize_single_line(col)
                    safe_reason = _sanitize_single_line(reason)
                    audit_comments.append(
                        f"% [Audit Row {idx} | {safe_col}] {safe_reason}"
                    )
                rendered_cols.append(val_tex)
            latex_lines.append("    " + " & ".join([row_title, row_year, *rendered_cols]) + r" \\")
        latex_lines.append("    \\bottomrule")
        latex_lines.append("  \\end{tabular}")
        if has_unverified:
            latex_lines.append(
                r"  \par\smallskip\footnotesize{$^{\dagger}$ Indicates low-confidence, unverified, or flagged cells requiring manual audit.}"
            )
        for comment in audit_comments:
            latex_lines.append(f"  {comment}")
        latex_lines.append("\\end{table}")
        return "\n".join(latex_lines) + "\n", "application/x-tex; charset=utf-8", f"matrix_{slug}.tex"

    raise ValueError(f"不支持的导出格式：{fmt}，仅支持 csv、markdown 或 latex。")
