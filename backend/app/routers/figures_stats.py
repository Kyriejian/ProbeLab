"""Modular FastAPI router for scientific statistics, booktabs tables, and publication figures."""
from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel

from .. import storage
from ..agents import paper_studio, pub_figure, stats_booktabs, stats_engine
from ..db import analysis_lineage

router = APIRouter(tags=["figures_and_stats"])


from fastapi.responses import Response


class StatsRunReq(BaseModel):
    test_type: str
    data: Any
    options: dict[str, Any] | None = None
    project_id: str = ""
    dataset_label: str = ""


class StatsFitReq(BaseModel):
    model_type: str
    x: list[float]
    y: list[float]
    options: dict[str, Any] | None = None
    project_id: str = ""
    dataset_label: str = ""


class StatsBooktabsReq(BaseModel):
    result: dict[str, Any] | None = None
    title: str | None = None
    caption: str | None = None
    label: str | None = None
    style: str = "nature"
    headers: list[Any] | None = None
    rows: list[list[Any]] | None = None
    alignments: list[str] | None = None
    note: str | None = None
    source_label: str | None = None


class FigureRenderReq(BaseModel):
    spec: Any
    include_png_base64: bool = True


class FigureExportPngReq(BaseModel):
    spec: Any
    dpi: Any = 300
    filename: str | None = None


class FigureSaveToPaperReq(BaseModel):
    paper_id: str
    spec: Any
    label: str | None = None
    caption: str | None = None
    title: str | None = None
    analysis_run_id: str = ""


@router.post("/api/stats/run")
def api_stats_run(req: StatsRunReq) -> dict[str, Any]:
    pid = str(req.project_id or "").strip()
    if pid and pid != "default" and not storage.get_project(pid):
        raise HTTPException(status_code=404, detail=f"找不到科研项目：{pid}")
    try:
        result = stats_engine.run_statistical_test(req.test_type, req.data, req.options or {})
    except (ValueError, KeyError, TypeError, ZeroDivisionError, ArithmeticError) as exc:
        raise HTTPException(status_code=400, detail=f"统计检验失败：{exc}") from exc
    if isinstance(result, dict):
        result.setdefault("test_type", req.test_type)
        if "p_value" not in result:
            if isinstance(result.get("p"), (int, float)):
                result["p_value"] = result["p"]
            elif isinstance(result.get("welch"), dict) and isinstance(result["welch"].get("p"), (int, float)):
                rec = str(result.get("recommended") or "").lower()
                preferred = (
                    result.get("student")
                    if rec == "student" and isinstance(result.get("student"), dict)
                    else result["welch"]
                )
                if isinstance(preferred.get("p"), (int, float)):
                    result["p_value"] = preferred["p"]
        if pid:
            data_sha = analysis_lineage.compute_canonical_sha256(req.data)
            summary_txt = str(
                result.get("report_snippet_zh") or result.get("report_snippet_en") or ""
            ).strip()
            saved = analysis_lineage.create_analysis_run(
                project_id=pid,
                kind="stats_test",
                test_type=str(result.get("test_type") or req.test_type),
                dataset_label=str(req.dataset_label or "").strip(),
                data_sha256=data_sha,
                params=req.options or {},
                input_snapshot={
                    "test_type": req.test_type,
                    "data": req.data,
                    "options": req.options or {},
                },
                result=result,
                summary_text=summary_txt,
                repro_code=str(result.get("reproduce_python") or ""),
            )
            result["analysis_run_id"] = saved["id"]
            result["data_sha256"] = saved["data_sha256"]
            result["persisted"] = True
    return result


@router.post("/api/stats/fit")
def api_stats_fit(req: StatsFitReq) -> dict[str, Any]:
    pid = str(req.project_id or "").strip()
    if pid and pid != "default" and not storage.get_project(pid):
        raise HTTPException(status_code=404, detail=f"找不到科研项目：{pid}")
    try:
        result = stats_engine.fit_scientific_model(req.model_type, req.x, req.y, req.options or {})
    except (ValueError, KeyError, TypeError, ZeroDivisionError, ArithmeticError) as exc:
        raise HTTPException(status_code=400, detail=f"科学模型拟合失败：{exc}") from exc
    if isinstance(result, dict):
        result.setdefault("model_type", result.get("model") or req.model_type)
        if pid:
            data_sha = analysis_lineage.compute_canonical_sha256({"x": req.x, "y": req.y})
            summary_txt = str(
                result.get("report_snippet_zh") or result.get("report_snippet_en") or ""
            ).strip()
            saved = analysis_lineage.create_analysis_run(
                project_id=pid,
                kind="curve_fit",
                test_type=str(result.get("model_type") or req.model_type),
                dataset_label=str(req.dataset_label or "").strip(),
                data_sha256=data_sha,
                params=req.options or {},
                input_snapshot={
                    "model_type": req.model_type,
                    "x": req.x,
                    "y": req.y,
                    "options": req.options or {},
                },
                result=result,
                summary_text=summary_txt,
                repro_code=str(result.get("reproduce_python") or ""),
            )
            result["analysis_run_id"] = saved["id"]
            result["data_sha256"] = saved["data_sha256"]
            result["persisted"] = True
    return result


@router.get("/api/projects/{project_id}/analysis-runs")
def api_list_analysis_runs(
    project_id: str,
    kind: str | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    pid = str(project_id or "").strip()
    if pid != "default" and not storage.get_project(pid):
        raise HTTPException(status_code=404, detail=f"找不到科研项目：{pid}")
    items, total = analysis_lineage.list_analysis_runs(pid, kind=kind, limit=limit)
    return {"items": items, "total": total}


@router.get("/api/projects/{project_id}/analysis-runs/{run_id}")
def api_get_analysis_run(project_id: str, run_id: str) -> dict[str, Any]:
    pid = str(project_id or "").strip()
    if pid != "default" and not storage.get_project(pid):
        raise HTTPException(status_code=404, detail=f"找不到科研项目：{pid}")
    item = analysis_lineage.get_analysis_run(pid, run_id)
    if not item:
        raise HTTPException(status_code=404, detail="找不到该项目的统计分析记录。")
    return {"item": item}


@router.post("/api/stats/booktabs")
def api_stats_booktabs(req: StatsBooktabsReq) -> dict[str, Any]:
    try:
        if req.result is not None:
            return stats_booktabs.format_stats_booktabs(
                req.result,
                title=req.title or req.caption,
                label=req.label,
                style=req.style,
            )
        if req.headers is not None and req.rows is not None:
            return stats_booktabs.format_direct_booktabs(
                caption=req.caption or req.title or "",
                label=req.label or "",
                headers=req.headers,
                rows=req.rows,
                alignments=req.alignments,
                note=req.note or "",
                source_label=req.source_label or "",
                style=req.style,
            )
        raise ValueError("请提供 result（统计/拟合结果对象）或 headers+rows（直接表格规格）。")
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, ArithmeticError) as exc:
        raise HTTPException(status_code=400, detail=f"LaTeX 三线表生成失败：{exc}") from exc


@router.post("/api/figures/render")
def api_figures_render(req: FigureRenderReq) -> dict[str, Any]:
    try:
        pub_figure._validate_figure_spec(req.spec)
        result = pub_figure.render_publication_figure(req.spec)
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, ArithmeticError) as exc:
        raise HTTPException(status_code=400, detail=f"出版级图件渲染失败：{exc}") from exc
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=str(result.get("error") or "出版级图件渲染失败。"))
    if not req.include_png_base64:
        result.pop("png_base64", None)
    result.setdefault("format", "svg")
    return result


@router.post("/api/figures/export-png")
def api_figures_export_png(req: FigureExportPngReq) -> Response:
    try:
        dpi = pub_figure._validate_dpi(req.dpi)
        pub_figure._validate_figure_spec(req.spec)
        png_bytes = pub_figure.render_png_preview_bytes(req.spec, dpi=dpi)
    except (OverflowError, FloatingPointError) as exc:
        raise HTTPException(
            status_code=400,
            detail=f"PNG 导出失败：输入数值溢出或超出可渲染浮点范围（{exc}）。",
        ) from exc
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, ArithmeticError) as exc:
        raise HTTPException(status_code=400, detail=f"PNG 导出失败：{exc}") from exc
    raw_name = (req.filename or str(req.spec.get("figure_type") or "figure")).strip()
    safe_stem = re.sub(r"[^A-Za-z0-9_\-.]+", "_", Path(raw_name).stem).strip("._-") or "figure"
    fname = f"{safe_stem}_{dpi}dpi.png"
    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@router.post("/api/figures/save-to-paper")
def api_figures_save_to_paper(req: FigureSaveToPaperReq) -> dict[str, Any]:
    paper = storage.get_paper_project(req.paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="找不到该论文项目。")

    linked_run: dict[str, Any] | None = None
    req_run_id = str(req.analysis_run_id or "").strip()
    if req_run_id:
        paper_pid = str(paper.get("project_id") or "default")
        linked_run = analysis_lineage.get_analysis_run(paper_pid, req_run_id)
        if not linked_run:
            owner = analysis_lineage.find_analysis_run_owner(req_run_id)
            if owner and owner != paper_pid:
                raise HTTPException(status_code=403, detail="无权跨项目关联其他项目的统计分析记录。")
            raise HTTPException(status_code=404, detail=f"找不到要关联的统计分析记录：{req_run_id}")
    try:
        pub_figure._validate_figure_spec(req.spec)
        bundle = pub_figure.build_paper_figure_bundle(req.spec)
    except (ValueError, KeyError, TypeError, AttributeError, IndexError, ArithmeticError) as exc:
        raise HTTPException(status_code=400, detail=f"论文图件生成失败：{exc}") from exc
    if not bundle.get("ok"):
        raise HTTPException(status_code=400, detail=str(bundle.get("error") or "论文图件生成失败。"))
    cwd = Path(paper["cwd"]).resolve()
    fig_dir = cwd / "figures"
    fig_dir.mkdir(parents=True, exist_ok=True)

    raw_label = (req.label or "").strip()
    stem_seed = raw_label.removeprefix("fig:") if raw_label else str(req.spec.get("figure_type") or "pub_figure")
    safe_stem = re.sub(r"[^A-Za-z0-9_\-]+", "_", stem_seed).strip("_-") or "pub_figure"
    base_stem = safe_stem
    idx = 2
    while any((fig_dir / f"{base_stem}{ext}").exists() for ext in (".png", ".svg", ".csv")):
        base_stem = f"{safe_stem}_{idx}"
        idx += 1

    png_path = fig_dir / f"{base_stem}.png"
    svg_path = fig_dir / f"{base_stem}.svg"
    csv_path = fig_dir / f"{base_stem}.csv"
    png_path.write_bytes(bundle["png_bytes"])
    svg_path.write_text(str(bundle.get("svg_text") or bundle.get("svg") or ""), encoding="utf-8")
    csv_path.write_text(str(bundle.get("csv_truth_text") or ""), encoding="utf-8")

    png_rel = png_path.relative_to(cwd).as_posix()
    svg_rel = svg_path.relative_to(cwd).as_posix()
    csv_rel = csv_path.relative_to(cwd).as_posix()

    try:
        meta = paper_studio.inspect_figure_file(cwd, png_rel)
    except Exception:
        meta = {
            "width_px": 0,
            "height_px": 0,
            "dpi": int(bundle.get("dpi") or 300),
            "file_kind": "png",
            "preview_path": png_rel,
        }

    existing_labels = {str(f["label"]) for f in (paper.get("figures") or [])}
    if raw_label:
        raw_body = raw_label.removeprefix("fig:")
        clean_body = re.sub(r"[^a-zA-Z0-9_\-]+", "_", raw_body).strip("_-") or "figure"
        cand = f"fig:{clean_body}"
        if cand in existing_labels:
            suffix = 2
            while f"{cand}_{suffix}" in existing_labels:
                suffix += 1
            label = f"{cand}_{suffix}"
        else:
            label = cand
    else:
        label = paper_studio.slugify_figure_label(base_stem, existing_labels)

    preset = str(bundle.get("preset") or "nature_single")
    span = "double" if "double" in preset else "single"
    width_spec = r"0.92\textwidth" if (paper.get("two_column") and span == "double") else r"0.96\linewidth"
    caption = (req.caption or "").strip() or str(bundle.get("caption_en") or bundle.get("caption_suggestion") or "").strip()
    title = (req.title or "").strip() or str(req.spec.get("title") or base_stem.replace("_", " ")).strip()
    data_summary = bundle.get("data_summary") if isinstance(bundle.get("data_summary"), dict) else {}

    fig = storage.create_paper_figure(
        paper_id=req.paper_id,
        label=label,
        title=title,
        file_path=png_rel,
        preview_path=meta.get("preview_path") or png_rel,
        file_kind="png",
        width_px=int(meta.get("width_px") or 0),
        height_px=int(meta.get("height_px") or 0),
        dpi=int(meta.get("dpi") or bundle.get("dpi") or 300),
        layout_span=span,
        width_spec=width_spec,
        caption=caption,
        key_findings=[],
        data_file_path=csv_rel,
        data_summary=data_summary,
    )
    updated_paper = storage.get_paper_project(req.paper_id)
    assert updated_paper is not None
    paper_studio.sync_paper_workspace_files(updated_paper)
    latex_snippet = paper_studio.build_figure_latex(fig, two_column=bool(updated_paper.get("two_column")))
    enriched_fig = {**fig, "latex_snippet": latex_snippet}

    lineage_edge_id = ""
    if linked_run is not None:
        edge = analysis_lineage.record_lineage_edge(
            project_id=str(paper.get("project_id") or "default"),
            source_kind="analysis_run",
            source_id=str(linked_run["id"]),
            source_label=str(linked_run.get("dataset_label") or linked_run.get("test_type") or linked_run["id"]),
            target_kind="paper_figure",
            target_id=str(fig["id"]),
            target_label=f"{fig['label']} · {fig['title']}".strip(" ·"),
            recorded_source_sha256=str(linked_run.get("data_sha256") or ""),
        )
        lineage_edge_id = str(edge["id"])

    resp_payload: dict[str, Any] = {
        "ok": True,
        "paper_id": req.paper_id,
        "figure_id": fig["id"],
        "label": fig["label"],
        "file_path": png_rel,
        "figure": enriched_fig,
        "latex_snippet": latex_snippet,
        "files": {
            "png": png_rel,
            "svg": svg_rel,
            "csv": csv_rel,
        },
        "warnings": bundle.get("warnings") or [],
    }
    if lineage_edge_id:
        resp_payload["lineage_edge_id"] = lineage_edge_id
        resp_payload["analysis_run_id"] = str(linked_run["id"])
    return resp_payload
