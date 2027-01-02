"""Round 8: Modular FastAPI router for entity lineage staleness and pre-submission quality gate."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException
from pydantic import BaseModel

from .. import storage
from ..agents import quality_gate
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
