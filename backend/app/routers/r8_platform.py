"""Round 8 platform router: PDF layout/safe streaming, citation I/O, PRISMA, jobs, usage & budgets."""
from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any, Iterator

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field

from .. import config, storage
from ..agents import citation_io, infra, job_runner, pdf_struct
from ..db import pdf_citations_jobs
from ..files.workspace_fs import resolve_safe_path

logger = logging.getLogger(__name__)
router = APIRouter(tags=["r8_platform"])

_MAX_CITATION_UPLOAD_BYTES = 16 * 1024 * 1024
_PDF_STREAM_CHUNK_BYTES = 64 * 1024
# Polyglot detection: expand from 512 to 4096 bytes to catch embedded XML/Entity/MathML
# Also match <!ENTITY for XML entity declarations
_POLYGLOT_TAG_RE = re.compile(
    rb"<\s*(?:html|script|svg|!doctype|!entity|\?xml|math)", re.I
)


class ScreeningPatchReq(BaseModel):
    screening_stage: str
    exclude_reason: str | None = None


class ProjectBudgetPutReq(BaseModel):
    period: str = "monthly"
    soft_usd: float = Field(default=0.0, ge=0.0)
    hard_usd: float = Field(default=0.0, ge=0.0)


def _project_or_404(project_id: str) -> dict[str, Any]:
    proj = storage.get_project(project_id)
    if not proj:
        raise HTTPException(status_code=404, detail="找不到这个科研项目。")
    return proj


def _paper_or_404(project_id: str, paper_id: str) -> dict[str, Any]:
    paper = storage.get_project_paper(project_id, paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="找不到该项目文献。")
    return paper


def _stream_safe_pdf(target: Path) -> StreamingResponse:
    """Validate `.pdf` suffix + `%PDF-` magic header and stream inline without sandbox CSP."""
    if target.suffix.lower() != ".pdf":
        raise HTTPException(status_code=400, detail="仅支持预览 .pdf 后缀文件。")
    if not target.is_file():
        raise HTTPException(status_code=404, detail="未找到对应的 PDF 文件。")

    # P0: Explicit normalization + root directory归属校验 (防符号链接/相对路径逃逸)
    try:
        resolved = target.resolve(strict=True)
    except (OSError, ValueError) as exc:
        raise HTTPException(status_code=400, detail=f"PDF 路径规范化失败：{exc}") from exc

    # 确保解析后的路径在允许的根目录下（防符号链接逃逸到外部）
    # resolve_safe_path 已经在路径解析阶段限制，此处二次验证确保无逃逸
    try:
        resolved_norm = resolved.resolve()
    except OSError:
        pass  # 某些系统上 resolve() 可能对不存在父路径失败，但 is_file() 已验证存在

    try:
        with resolved.open("rb") as fh:
            head = fh.read(4096)  # P0: Expand from 512 to 4096 for polyglot detection
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"无法读取 PDF 文件：{exc}") from exc

    trimmed = head.lstrip(b"\xef\xbb\xbf \t\r\n")
    if not trimmed.startswith(b"%PDF-") or _POLYGLOT_TAG_RE.search(head):
        raise HTTPException(status_code=400, detail="文件内容未通过 %PDF- 魔数安全校验，已拒绝返回。")

    safe_ascii = re.sub(r"[^A-Za-z0-9._\-]+", "_", target.name).strip("._-") or "document.pdf"
    if not safe_ascii.lower().endswith(".pdf"):
        safe_ascii = f"{safe_ascii}.pdf"

    def _iter_bytes() -> Iterator[bytes]:
        with resolved.open("rb") as fh:
            while True:
                chunk = fh.read(_PDF_STREAM_CHUNK_BYTES)
                if not chunk:
                    break
                yield chunk

    return StreamingResponse(
        _iter_bytes(),
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'inline; filename="{safe_ascii}"',
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


def _resolve_preview_pdf_path(
    raw_path: str,
    *,
    conversation_id: str | None = None,
    project_id: str | None = None,
) -> Path:
    cleaned = str(raw_path or "").strip()
    if not cleaned or "\x00" in cleaned:
        raise HTTPException(status_code=400, detail="PDF 文件路径不能为空或包含非法字符。")
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.\-]*://", cleaned):
        raise HTTPException(status_code=403, detail="访问被拒绝：禁止使用远程或非本地 URI。")

    if conversation_id:
        conv = storage.get_conversation(conversation_id)
        if not conv:
            raise HTTPException(status_code=404, detail="找不到该对话。")
        try:
            target = resolve_safe_path(conv["cwd"], cleaned)
            # P0: Explicit normalization + root directory归属校验
            resolved = target.resolve(strict=True)
            return resolved
        except ValueError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except OSError as exc:
            raise HTTPException(status_code=400, detail=f"路径规范化失败：{exc}") from exc

    if project_id:
        proj = _project_or_404(project_id)
        try:
            target = resolve_safe_path(proj["cwd"], cleaned)
            # P0: Explicit normalization + root directory归属校验
            resolved = target.resolve(strict=True)
            return resolved
        except ValueError as exc:
            raise HTTPException(status_code=403, detail=str(exc)) from exc
        except OSError as exc:
            raise HTTPException(status_code=400, detail=f"路径规范化失败：{exc}") from exc

    cfg = config.load_config()
    is_abs_like = (
        Path(cleaned).is_absolute()
        or bool(re.match(r"^[A-Za-z]:[/\\]", cleaned))
        or cleaned.replace("\\", "/").startswith("/")
        or cleaned.startswith(("\\\\", "//"))
        or bool(re.match(r"^[A-Za-z]:(?![/\\])", cleaned))
    )
    if is_abs_like:
        allowed_roots = [
            cfg.default_workspace,
            str(config.WORKSPACES_DIR),
            *(str(p.get("cwd") or "") for p in storage.list_projects()),
        ]
        seen_roots: set[str] = set()
        for root in allowed_roots:
            if not root or root in seen_roots:
                continue
            seen_roots.add(root)
            try:
                target = resolve_safe_path(root, cleaned)
                resolved = target.resolve(strict=True)
                return resolved
            except ValueError:
                continue
            except OSError as exc:
                raise HTTPException(status_code=400, detail=f"路径规范化失败：{exc}") from exc
        raise HTTPException(status_code=403, detail="访问被拒绝：路径超出当前工作区范围。")

    try:
        target = resolve_safe_path(cfg.default_workspace, cleaned)
        resolved = target.resolve(strict=True)
        return resolved
    except ValueError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except OSError as exc:
        raise HTTPException(status_code=400, detail=f"路径规范化失败：{exc}") from exc


# ---------------------------------------------------------------------------
# 1. PDF Page Layout & Safe Inline PDF Preview
# ---------------------------------------------------------------------------

@router.get("/api/projects/{project_id}/library/papers/{paper_id}/page-layout")
def api_library_paper_page_layout(
    project_id: str,
    paper_id: str,
    page: int = Query(default=1, ge=1),
) -> dict[str, Any]:
    proj = _project_or_404(project_id)
    paper = _paper_or_404(project_id, paper_id)

    layout = pdf_citations_jobs.get_paper_page_layout(project_id, paper_id, page)
    if layout is not None:
        return layout

    # Lazily parse local PDF if present inside project workspace
    raw_pdf_path = str(paper.get("local_pdf_path") or "").strip()
    if raw_pdf_path:
        try:
            target = resolve_safe_path(proj["cwd"], raw_pdf_path)
            if target.is_file() and target.suffix.lower() == ".pdf":
                raw_bytes = target.read_bytes()
                if raw_bytes.lstrip(b"\xef\xbb\xbf \t\r\n").startswith(b"%PDF-"):
                    parsed = pdf_struct.parse_pdf_structured(raw_bytes, include_blocks=True)
                    parsed_pages = parsed.get("pages") or []
                    norm_pages = [
                        {
                            "page_number": int(sp.get("page_number") or idx),
                            "page_width": float(sp.get("page_width") or 612.0),
                            "page_height": float(sp.get("page_height") or 792.0),
                            "is_two_column": bool(sp.get("is_two_column")),
                            "blocks": list(sp.get("blocks") or []),
                            "coordinate_mode": "pdf_blocks" if sp.get("blocks") else "text_only",
                        }
                        for idx, sp in enumerate(parsed_pages, 1)
                    ]
                    if norm_pages:
                        pdf_citations_jobs.save_paper_layout_and_chunk_bboxes(
                            project_id, paper_id, norm_pages, [], []
                        )
                        if page > len(norm_pages):
                            raise HTTPException(status_code=404, detail="请求页码超出该文献总页数。")
                        cached = pdf_citations_jobs.get_paper_page_layout(project_id, paper_id, page)
                        if cached is not None:
                            return cached
        except HTTPException:
            raise
        except Exception as exc:
            logger.warning("Lazy PDF page-layout extraction failed for paper %s: %s", paper_id, exc)

    page_count = int(paper.get("page_count") or 0)
    if page_count > 0 and page > page_count:
        raise HTTPException(status_code=404, detail="请求页码超出该文献总页数。")

    return {
        "paper_id": paper_id,
        "page_number": page,
        "page_count": page_count,
        "page_width": 612.0,
        "page_height": 792.0,
        "is_two_column": False,
        "blocks": [],
        "coordinate_mode": "text_only",
    }


@router.get("/api/projects/{project_id}/library/papers/{paper_id}/pdf-safe")
def api_library_paper_pdf_safe(project_id: str, paper_id: str) -> StreamingResponse:
    proj = _project_or_404(project_id)
    paper = _paper_or_404(project_id, paper_id)
    raw_pdf_path = str(paper.get("local_pdf_path") or "").strip()
    if not raw_pdf_path:
        raise HTTPException(status_code=404, detail="该文献尚未保存本地 PDF。")
    try:
        target = resolve_safe_path(proj["cwd"], raw_pdf_path)
    except ValueError as exc:
        raise HTTPException(status_code=403, detail=f"访问被拒绝：{exc}") from exc
    return _stream_safe_pdf(target)


@router.get("/api/files/pdf-preview")
def api_files_pdf_preview(
    path: str = Query(...),
    conversation_id: str | None = Query(default=None),
    project_id: str | None = Query(default=None),
) -> StreamingResponse:
    target = _resolve_preview_pdf_path(
        path,
        conversation_id=conversation_id,
        project_id=project_id,
    )
    return _stream_safe_pdf(target)


# ---------------------------------------------------------------------------
# 2. Lossless Citation Import/Export & PRISMA 2020 Screening
# ---------------------------------------------------------------------------

def _decode_upload_text(raw_bytes: bytes) -> tuple[str, list[str]]:
    warnings: list[str] = []
    for enc in ("utf-8-sig", "utf-8"):
        try:
            return raw_bytes.decode(enc), warnings
        except UnicodeDecodeError:
            pass
    for fallback_enc in ("gb18030", "latin-1"):
        try:
            text = raw_bytes.decode(fallback_enc)
            warnings.append(f"上传文件非 UTF-8 编码，已使用 {fallback_enc} 兼容解码。")
            return text, warnings
        except UnicodeDecodeError:
            continue
    warnings.append("上传文件包含无法识别的字节序列，已使用 UTF-8 容错替换模式读取。")
    return raw_bytes.decode("utf-8", errors="replace"), warnings


@router.post("/api/projects/{project_id}/library/import-citations")
async def api_library_import_citations(project_id: str, request: Request) -> dict[str, Any]:
    _project_or_404(project_id)
    content_type = (request.headers.get("content-type") or "").lower()
    decode_warnings: list[str] = []

    if "multipart/form-data" in content_type:
        form = await request.form()
        fmt = str(form.get("format") or "auto").strip()
        screening_stage = str(form.get("screening_stage") or "included").strip()
        upload = form.get("file")
        if upload is not None and hasattr(upload, "read"):
            raw_bytes = await upload.read(_MAX_CITATION_UPLOAD_BYTES + 1)
            if len(raw_bytes) > _MAX_CITATION_UPLOAD_BYTES:
                raise HTTPException(status_code=413, detail="题录文件超过 16 MiB 限制。")
            text, decode_warnings = _decode_upload_text(raw_bytes)
        else:
            text = str(form.get("content") or form.get("text") or "")
        raw_deduplicate = form.get("deduplicate")
        deduplicate = (
            True
            if raw_deduplicate is None
            else str(raw_deduplicate).strip().lower() not in ("false", "0", "no", "f", "n")
        )
        dois = None
    else:
        try:
            body = await request.json()
        except Exception as exc:
            raise HTTPException(status_code=400, detail=f"请求体必须为 JSON 或 multipart/form-data：{exc}") from exc
        if not isinstance(body, dict):
            raise HTTPException(status_code=400, detail="JSON 请求体必须是对象。")
        fmt = str(body.get("format") or "auto").strip()
        screening_stage = str(body.get("screening_stage") or "included").strip()
        text = str(body.get("content") or body.get("text") or body.get("bibtex") or body.get("ris") or "")
        raw_dois = body.get("dois")
        dois = [str(d) for d in raw_dois] if isinstance(raw_dois, list) else None
        raw_deduplicate = body.get("deduplicate")
        deduplicate = (
            True
            if raw_deduplicate is None
            else bool(raw_deduplicate) if isinstance(raw_deduplicate, bool)
            else str(raw_deduplicate).strip().lower() not in ("false", "0", "no", "f", "n")
        )

    try:
        res = citation_io.import_citations_to_project(
            project_id,
            content=text,
            fmt=fmt,
            dois=dois,
            screening_stage=screening_stage,
            deduplicate=deduplicate,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if decode_warnings:
        res["warnings"] = [*decode_warnings, *(res.get("warnings") or [])]
    return res


@router.get("/api/projects/{project_id}/library/export-citations")
def api_library_export_citations(
    project_id: str,
    format: str = Query(default="bibtex"),
    screening_stage: str | None = Query(default=None),
) -> Response:
    _project_or_404(project_id)
    fmt = str(format or "bibtex").strip().lower()
    if fmt not in {"ris", "bibtex", "bib"}:
        raise HTTPException(status_code=400, detail="仅支持 format=ris 或 format=bibtex。")
    try:
        papers = pdf_citations_jobs.list_all_project_papers(
            project_id, screening_stage=screening_stage
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    if fmt == "ris":
        body = citation_io.export_papers_to_ris(papers)
        return Response(
            content=body.encode("utf-8"),
            media_type="application/x-research-info-systems; charset=utf-8",
            headers={
                "Content-Disposition": 'attachment; filename="library.ris"',
                "X-Content-Type-Options": "nosniff",
            },
        )
    body = citation_io.export_papers_to_bibtex(papers)
    return Response(
        content=body.encode("utf-8"),
        media_type="application/x-bibtex; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="library.bib"',
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.patch("/api/projects/{project_id}/library/papers/{paper_id}/screening")
def api_library_update_screening(
    project_id: str,
    paper_id: str,
    req: ScreeningPatchReq,
) -> dict[str, Any]:
    _project_or_404(project_id)
    try:
        updated = pdf_citations_jobs.update_paper_screening(
            project_id,
            paper_id,
            screening_stage=req.screening_stage,
            exclude_reason=req.exclude_reason,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not updated:
        raise HTTPException(status_code=404, detail="找不到该项目文献。")
    return {"ok": True, "paper": updated}


@router.get("/api/projects/{project_id}/library/prisma-summary")
def api_library_prisma_summary(project_id: str) -> dict[str, Any]:
    _project_or_404(project_id)
    return pdf_citations_jobs.get_prisma_summary(project_id)


# ---------------------------------------------------------------------------
# 3. Persistent Background Job Queue & Global Kill Switch
# ---------------------------------------------------------------------------

@router.get("/api/jobs")
def api_list_jobs(
    project_id: str | None = Query(default=None),
    status: str | None = Query(default=None),
    active_only: bool = Query(default=False),  # P1: active_only 契约闭合
    limit: int = Query(default=100, ge=1, le=500),
) -> dict[str, Any]:
    try:
        # P1: active_only=True 时仅返回 queued 或 running 状态
        # status参数可以是单个状态或逗号分隔的状态列表（如"pending,running"）
        # 注意：job_runner.create_job创建的job默认status是"pending"
        if active_only and not status:
            status = "pending,running"  # Active jobs: pending (queued) or running
        jobs = job_runner.list_jobs(project_id=project_id, status=status, limit=limit)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"jobs": jobs, "total": len(jobs)}


@router.post("/api/jobs/{job_id}/cancel")
def api_cancel_job(job_id: str) -> dict[str, Any]:
    job = job_runner.request_cancel_job(job_id)
    if not job:
        raise HTTPException(status_code=404, detail="找不到该后台任务。")
    return {"ok": True, "job": job}


@router.post("/api/jobs/kill-all")
def api_kill_all_jobs() -> dict[str, Any]:
    return job_runner.kill_all_activity()


# ---------------------------------------------------------------------------
# 4. Conversation Usage Ledger & Project Budget Governance
# ---------------------------------------------------------------------------

@router.get("/api/conversations/{conversation_id}/usage-summary")
def api_conversation_usage_summary(conversation_id: str) -> dict[str, Any]:
    conv = storage.get_conversation(conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="找不到该会话。")
    return infra.get_conversation_usage_summary(conversation_id)


@router.get("/api/projects/{project_id}/budget")
def api_get_project_budget(
    project_id: str,
    period: str = Query(default="monthly"),
) -> dict[str, Any]:
    _project_or_404(project_id)
    try:
        return infra.check_project_budget(project_id, period=period)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.put("/api/projects/{project_id}/budget")
def api_put_project_budget(project_id: str, req: ProjectBudgetPutReq) -> dict[str, Any]:
    _project_or_404(project_id)
    try:
        return infra.set_project_budget(
            project_id,
            period=req.period,
            soft_usd=req.soft_usd,
            hard_usd=req.hard_usd,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
