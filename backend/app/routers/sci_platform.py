"""Round 9 Track 9B modular FastAPI router: advanced scientific stats & reproducible ZIP bundles.

Note: Route mounting into ``app.main`` is deferred to the Round 9 integration pass.
This module is fully self-contained and tested via an isolated ``FastAPI()`` app.
"""
from __future__ import annotations

from typing import Any

import numpy as np
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel

from .. import storage
from ..agents import repro_bundle, sci_extra, stats_engine
from ..db import analysis_lineage

router = APIRouter(tags=["sci_platform"])

_ADVANCED_METHOD_SET = frozenset({
    "dunnett", "dunnett_test", "dunnett_posthoc",
    "correlation_matrix", "corr_matrix",
    "pca", "pca_analysis",
    "survival_km", "kaplan_meier", "km", "km_survival", "survival",
    "dose_response_4pl", "4pl", "hill", "dose_response", "four_parameter_logistic",
})

_CURVE_FIT_MODEL_SET = frozenset({
    "pseudo_first_order", "pfo",
    "first_order_decay", "decay",
    "pseudo_second_order", "pso",
    "langmuir", "freundlich", "arrhenius",
    "spectrum_deconvolution", "spectrum", "deconvolution",
    "eis_nyquist", "eis", "nyquist",
})


class AdvancedStatsReq(BaseModel):
    method: str
    data: Any
    options: Any = None
    project_id: str = ""
    dataset_label: str = ""


class ReproBundleReq(BaseModel):
    method: str = ""
    kind: str = ""
    data: Any = None
    options: Any = None
    result: Any = None
    run_id: str = ""
    dataset_label: str = ""
    filename: str = ""
    sanitize_csv: bool = True


def _require_existing_project(project_id: str) -> str:
    pid = str(project_id or "").strip()
    if pid and pid != "default" and not storage.get_project(pid):
        raise HTTPException(status_code=404, detail=f"找不到科研项目：{pid}")
    return pid


@router.post("/api/stats/advanced")
def api_stats_advanced(req: AdvancedStatsReq) -> dict[str, Any]:
    """Run one of the 5 advanced scientific statistical methods with strict 400 validation."""
    pid = _require_existing_project(req.project_id)
    if req.options is not None and not isinstance(req.options, dict):
        raise HTTPException(status_code=400, detail="参数 options 必须是 JSON 对象。")
    opts = req.options or {}

    try:
        result = sci_extra.run_advanced_analysis(req.method, req.data, opts)
    except (ValueError, KeyError, TypeError, ZeroDivisionError, ArithmeticError, np.linalg.LinAlgError) as exc:
        raise HTTPException(status_code=400, detail=f"高级统计分析失败：{exc}") from exc

    canonical_method = str(result.get("method") or req.method).strip()
    if pid:
        kind = "curve_fit" if canonical_method == "dose_response_4pl" else "stats_test"
        data_sha = analysis_lineage.compute_canonical_sha256(req.data)
        summary_txt = str(
            result.get("report_snippet_zh") or result.get("report_snippet_en") or ""
        ).strip()
        saved = analysis_lineage.create_analysis_run(
            project_id=pid,
            kind=kind,
            test_type=canonical_method,
            dataset_label=str(req.dataset_label or "").strip(),
            data_sha256=data_sha,
            params=opts,
            input_snapshot={
                "method": canonical_method,
                "data": req.data,
                "options": opts,
            },
            result=result,
            summary_text=summary_txt,
            repro_code=str(result.get("reproduce_python") or ""),
        )
        result["analysis_run_id"] = saved["id"]
        result["data_sha256"] = saved["data_sha256"]
        result["persisted"] = True
    return result


@router.post("/api/stats/repro-bundle")
def api_stats_repro_bundle(req: ReproBundleReq) -> Response:
    """Build and stream a reproducible `.zip` bundle directly from data/result."""
    if req.options is not None and not isinstance(req.options, dict):
        raise HTTPException(status_code=400, detail="参数 options 必须是 JSON 对象。")
    opts = req.options or {}

    try:
        if req.result is not None:
            if not isinstance(req.result, dict):
                raise ValueError("result 必须是 JSON 对象。")
            eff_result = req.result
            eff_method = str(
                req.method or eff_result.get("method") or eff_result.get("test") or eff_result.get("model") or "analysis"
            ).strip()
        else:
            raw_method = str(req.method or "").strip()
            if not raw_method:
                raise ValueError("请提供 result 对象，或同时提供 method 与 data 以计算并打包。")
            if req.data is None:
                raise ValueError("未提供 result 时，data 不能为空。")
            mkey = raw_method.lower().replace("-", "_").replace(" ", "_")
            if mkey in _ADVANCED_METHOD_SET:
                eff_result = sci_extra.run_advanced_analysis(raw_method, req.data, opts)
                eff_method = str(eff_result.get("method") or raw_method)
            elif mkey in _CURVE_FIT_MODEL_SET:
                if not isinstance(req.data, dict) or "x" not in req.data or "y" not in req.data:
                    raise ValueError("曲线拟合打包需要 data.x 与 data.y。")
                eff_result = stats_engine.fit_scientific_model(raw_method, req.data["x"], req.data["y"], opts)
                eff_method = str(eff_result.get("model") or raw_method)
            else:
                eff_result = stats_engine.run_statistical_test(raw_method, req.data, opts)
                eff_method = str(eff_result.get("test") or raw_method)

        zip_bytes = repro_bundle.build_repro_zip_bytes(
            method=eff_method,
            kind=req.kind,
            input_data=req.data,
            options=opts,
            result=eff_result,
            run_id=req.run_id,
            dataset_label=req.dataset_label,
            sanitize_csv=bool(req.sanitize_csv),
        )
    except (ValueError, KeyError, TypeError, ZeroDivisionError, ArithmeticError, np.linalg.LinAlgError) as exc:
        raise HTTPException(status_code=400, detail=f"可复现数据包生成失败：{exc}") from exc

    fname = repro_bundle.build_repro_filename(eff_method, run_id=req.run_id, custom_name=req.filename)
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{fname}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


@router.get("/api/projects/{project_id}/analysis-runs/{run_id}/repro-bundle")
def api_export_analysis_run_repro_bundle(
    project_id: str,
    run_id: str,
    sanitize_csv: bool = Query(default=True),
) -> Response:
    """Export a persisted analysis run as a reproducible `.zip` archive with strict IDOR guard."""
    pid = str(project_id or "").strip()
    if not pid:
        raise HTTPException(status_code=400, detail="project_id 不能为空。")
    if pid != "default" and not storage.get_project(pid):
        raise HTTPException(status_code=404, detail=f"找不到科研项目：{pid}")

    item = analysis_lineage.get_analysis_run(pid, run_id)
    if not item:
        owner = analysis_lineage.find_analysis_run_owner(run_id)
        if owner and owner != pid:
            raise HTTPException(status_code=403, detail="无权跨项目导出其他项目的统计分析复现包。")
        raise HTTPException(status_code=404, detail="找不到该项目的统计分析记录。")

    try:
        zip_bytes = repro_bundle.build_repro_zip_bytes(
            analysis_run=item,
            sanitize_csv=bool(sanitize_csv),
        )
    except (ValueError, KeyError, TypeError, ArithmeticError) as exc:
        raise HTTPException(status_code=400, detail=f"可复现数据包导出失败：{exc}") from exc

    fname = repro_bundle.build_repro_filename(str(item.get("test_type") or "analysis"), run_id=str(item.get("id") or ""))
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{fname}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )
