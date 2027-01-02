"""Round 8: Modular FastAPI router for entity lineage staleness and pre-submission quality gate."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query
from pydantic import BaseModel

from .. import storage
from ..agents import pub_export_gate, quality_gate
from ..db import analysis_lineage

router = APIRouter(tags=["lineage_and_quality_gate"])


class QualityGateReq(BaseModel):
    project_id: str | None = None


def _require_project(project_id: str) -> str:
    pid = str(project_id or "").strip()
    if not pid:
        raise HTTPException(status_code=400, detail="project_id 不能为空。")
    if pid != "default" and not storage.get_project(pid):
        raise HTTPException(status_code=404, detail=f"找不到科研项目：{pid}")
    return pid


@router.get("/api/projects/{project_id}/lineage/stale")
def api_list_stale_lineage(project_id: str) -> dict[str, Any]:
    pid = _require_project(project_id)
    items = analysis_lineage.list_stale_lineage(pid)
    return {
        "items": items,
        "stale_count": len(items),
    }


@router.post("/api/projects/{project_id}/lineage/{edge_id}/ack")
def api_ack_lineage_edge(project_id: str, edge_id: str) -> dict[str, Any]:
    pid = _require_project(project_id)
    updated = analysis_lineage.ack_lineage_edge(pid, edge_id)
    if not updated:
        raise HTTPException(status_code=404, detail="找不到该项目的血缘边记录。")
    return {
        "ok": True,
        "id": updated["id"],
        "edge": updated,
    }


@router.post("/api/papers/{paper_id}/quality-gate")
def api_paper_quality_gate(
    paper_id: str,
    req: QualityGateReq | None = Body(default=None),
) -> dict[str, Any]:
    opts = req or QualityGateReq()
    try:
        return quality_gate.run_paper_quality_gate(
            paper_id,
            project_id=opts.project_id,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.get("/api/papers/{paper_id}/export-readiness")
def api_paper_export_readiness(
    paper_id: str,
    project_id: str | None = Query(default=None),
    export_format: str = Query(default="docx"),
    min_dpi: int = Query(default=pub_export_gate.DEFAULT_MIN_DPI, ge=72, le=1200),
    strict_dpi: bool = Query(default=False),
    strict_lineage: bool = Query(default=False),
    block_on_paper_stale: bool = Query(default=True),
) -> dict[str, Any]:
    pid_filter = str(project_id or "").strip()
    if pid_filter and pid_filter not in {"default", "all"} and not storage.get_project(pid_filter):
        raise HTTPException(status_code=404, detail=f"找不到科研项目：{pid_filter}")
    try:
        return pub_export_gate.evaluate_export_readiness(
            paper_id,
            project_id=pid_filter or None,
            export_format=export_format,
            min_dpi=min_dpi,
            strict_dpi=strict_dpi,
            strict_lineage=strict_lineage,
            block_on_paper_stale=block_on_paper_stale,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
