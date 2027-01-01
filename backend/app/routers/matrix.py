"""REST router for upgraded literature comparison matrices (presets, cell edits, append, export)."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel

from .. import storage
from ..agents import matrix_engine

router = APIRouter(tags=["literature_matrix"])


class MatrixCellUpdateItem(BaseModel):
    paper_id: str
    column: str
    value: str | None = None
    verified: bool | None = None
    flag_note: str | None = None
    note: str | None = None
    source_quote: str | None = None
    exact_quote: str | None = None
    page_number: int | None = None


class MatrixCellsPatchReq(BaseModel):
    updates: list[MatrixCellUpdateItem] | None = None
    paper_id: str | None = None
    column: str | None = None
    value: str | None = None
    verified: bool | None = None
    flag_note: str | None = None
    note: str | None = None
    source_quote: str | None = None
    exact_quote: str | None = None
    page_number: int | None = None


class MatrixAppendPapersReq(BaseModel):
    paper_ids: list[str]


def _project_or_404(project_id: str) -> dict[str, Any]:
    proj = storage.get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="找不到这个科研项目。")
    return proj


@router.get("/api/library/matrix-presets")
def api_matrix_presets() -> dict[str, Any]:
    presets = matrix_engine.get_matrix_presets()
    return {"presets": presets, "count": len(presets)}


@router.patch("/api/projects/{project_id}/library/matrices/{matrix_id}/cells")
def api_patch_matrix_cells(
    project_id: str,
    matrix_id: str,
    req: MatrixCellsPatchReq,
) -> dict[str, Any]:
    _project_or_404(project_id)
    raw_updates: list[dict[str, Any]] = []
    if req.updates:
        raw_updates = [item.model_dump(exclude_unset=True) for item in req.updates]
    elif req.paper_id and req.column:
        single = req.model_dump(exclude={"updates"}, exclude_unset=True)
        raw_updates = [single]
    else:
        raise HTTPException(status_code=400, detail="请提供 updates 数组或单格 paper_id 与 column。")

    try:
        return matrix_engine.update_matrix_cells(project_id, matrix_id, raw_updates)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.post("/api/projects/{project_id}/library/matrices/{matrix_id}/append-papers")
async def api_append_matrix_papers(
    project_id: str,
    matrix_id: str,
    req: MatrixAppendPapersReq,
) -> dict[str, Any]:
    _project_or_404(project_id)
    try:
        return await matrix_engine.append_papers_to_matrix(
            project_id,
            matrix_id,
            req.paper_ids,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/projects/{project_id}/library/matrices/{matrix_id}/export")
def api_export_matrix(
    project_id: str,
    matrix_id: str,
    format: str = Query(default="csv"),
) -> Response:
    _project_or_404(project_id)
    try:
        content, media_type, filename = matrix_engine.export_matrix(project_id, matrix_id, format)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return Response(
        content=content.encode("utf-8"),
        media_type=media_type,
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
