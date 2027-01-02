"""REST router for Research Crystals lifecycle, recall, and knowledge-card bridging."""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Body, HTTPException, Query
from pydantic import BaseModel

from .. import crystals as crystals_mod
from .. import storage

router = APIRouter(tags=["research_crystals"])


class CreateCrystalReq(BaseModel):
    project_id: str = "default"
    scope: str = "project"
    crystal_type: str = "insight"
    status: str = "candidate"
    source_kind: str = "research_note"
    origin_type: str | None = None
    title: str
    content: str = ""
    evidence_quote: str = ""
    source_quote: str | None = None
    source_uri: str = ""
    source_label: str = ""
    citation_key: str = ""
    paper_id: str | None = None
    doi: str | None = None
    page_number: int | None = None
    supersedes_id: str = ""
    tags: list[str] | None = None
    pinned: bool = False
    auto_recall: bool = True


class UpdateCrystalReq(BaseModel):
    project_id: str | None = None
    scope: str | None = None
    crystal_type: str | None = None
    status: str | None = None
    source_kind: str | None = None
    title: str | None = None
    content: str | None = None
    evidence_quote: str | None = None
    source_uri: str | None = None
    source_label: str | None = None
    citation_key: str | None = None
    supersedes_id: str | None = None
    tags: list[str] | None = None
    pinned: bool | None = None
    auto_recall: bool | None = None
    reverify_confirmed: bool = False


class BridgeKnowledgeReq(BaseModel):
    project_id: str | None = None
    scope: str = "project"
    pinned: bool | None = None
    auto_recall: bool = True
    crystal_type: str | None = None


@router.get("/api/crystals/recall")
def api_recall_crystals(
    project_id: str = Query(default="default"),
    q: str = Query(default=""),
    limit: int = Query(default=8, ge=1, le=50),
    crystal_type: str | None = Query(default=None),
) -> dict[str, Any]:
    try:
        items = crystals_mod.recall_crystals(
            project_id,
            q=q,
            limit=limit,
            increment_usage=False,
            crystal_type=crystal_type,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "crystals": items,
        "count": len(items),
        "project_id": project_id,
        "query": q,
    }


@router.get("/api/crystals")
def api_list_crystals(
    project_id: str | None = Query(default=None),
    scope: str | None = Query(default=None),
    crystal_type: str | None = Query(default=None),
    status: str | None = Query(default=None),
    q: str = Query(default=""),
    pinned_only: bool = Query(default=False),
    include_global: bool = Query(default=True),
    limit: int = Query(default=200, ge=1, le=500),
) -> dict[str, Any]:
    try:
        items = crystals_mod.list_crystals(
            project_id=project_id,
            scope=scope,
            crystal_type=crystal_type,
            status=status,
            q=q,
            pinned_only=pinned_only,
            include_global=include_global,
            limit=limit,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {
        "crystals": items,
        "counts": crystals_mod.summarize_crystals(items),
    }


@router.post("/api/crystals")
def api_create_crystal(req: CreateCrystalReq) -> dict[str, Any]:
    pid = str(req.project_id or "default").strip() or "default"
    if pid != "default" and not storage.get_project(pid):
        raise HTTPException(status_code=404, detail=f"找不到科研项目：{pid}")

    resolved_evidence = (req.evidence_quote or req.source_quote or "").strip()
    resolved_source_kind = str(req.source_kind or "research_note").strip().lower()
    if resolved_source_kind == "library_matrix":
        origin_hint = str(req.origin_type or "").strip().lower()
        is_lit = origin_hint != "internal" and (
            origin_hint == "literature"
            or bool((req.doi or "").strip())
            or bool((req.paper_id or "").strip())
        )
        resolved_source_kind = "literature_quote" if is_lit else "research_note"
    resolved_uri = (req.source_uri or "").strip()
    if not resolved_uri and req.paper_id:
        resolved_uri = f"probelab://library/{req.paper_id.strip()}"
        if req.page_number is not None:
            resolved_uri += f"#page={int(req.page_number)}"
    resolved_label = (req.source_label or "").strip()
    if not resolved_label and req.doi:
        resolved_label = f"DOI: {req.doi.strip()}"

    try:
        crystal = crystals_mod.create_crystal(
            project_id=pid,
            scope=req.scope,
            crystal_type=req.crystal_type,
            status=req.status,
            source_kind=resolved_source_kind,
            title=req.title,
            content=req.content,
            evidence_quote=resolved_evidence,
            source_uri=resolved_uri,
            source_label=resolved_label,
            citation_key=req.citation_key,
            supersedes_id=req.supersedes_id,
            tags=req.tags,
            pinned=req.pinned,
            auto_recall=req.auto_recall,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "crystal": crystal}


@router.post("/api/crystals/from-knowledge/{card_id}")
def api_crystal_from_knowledge(
    card_id: str,
    project_id: str | None = Query(default=None),
    req: BridgeKnowledgeReq | None = Body(default=None),
) -> dict[str, Any]:
    opts = req or BridgeKnowledgeReq()
    q_pid = (project_id or "").strip()
    b_pid = (opts.project_id or "").strip()
    if q_pid and b_pid and q_pid != b_pid:
        raise HTTPException(status_code=403, detail="请求中的 project_id 不一致。")
    eff_pid = q_pid or b_pid or None
    try:
        crystal = crystals_mod.bridge_from_knowledge_card(
            card_id,
            scope=opts.scope,
            pinned=opts.pinned,
            auto_recall=opts.auto_recall,
            crystal_type_override=opts.crystal_type,
            expected_project_id=eff_pid,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"ok": True, "crystal": crystal, "source_card_id": card_id}


@router.patch("/api/crystals/{crystal_id}")
def api_update_crystal(
    crystal_id: str,
    req: UpdateCrystalReq,
    project_id: str | None = Query(default=None),
) -> dict[str, Any]:
    payload = req.model_dump(exclude_unset=True)
    body_pid = str(payload.pop("project_id", None) or "").strip()
    q_pid = str(project_id or "").strip()
    if q_pid and body_pid and q_pid != body_pid:
        raise HTTPException(status_code=403, detail="请求中的 project_id 不一致。")
    eff_pid = q_pid or body_pid or None
    try:
        updated = crystals_mod.update_crystal(
            crystal_id,
            expected_project_id=eff_pid,
            **payload,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not updated:
        raise HTTPException(status_code=404, detail="找不到该科研结晶。")
    return {
        "ok": True,
        "crystal": updated,
        "verification_invalidated": bool(updated.get("verification_invalidated")),
        "verification_invalidated_reason": str(updated.get("verification_invalidated_reason") or ""),
        "content_sha256": str(updated.get("content_sha256") or ""),
    }


@router.delete("/api/crystals/{crystal_id}")
def api_delete_crystal(
    crystal_id: str,
    project_id: str | None = Query(default=None),
) -> dict[str, Any]:
    try:
        ok = crystals_mod.delete_crystal(
            crystal_id,
            expected_project_id=(project_id or "").strip() or None,
        )
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    if not ok:
        raise HTTPException(status_code=404, detail="找不到该科研结晶。")
    return {"ok": True, "deleted": True, "id": crystal_id}
