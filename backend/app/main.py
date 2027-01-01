"""FastAPI application exposing all DeepLab Scientific Research Agent REST and SSE APIs."""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import Body, FastAPI, File, Form, HTTPException, Query, UploadFile, WebSocket
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
import asyncio
import os
import re
import json
import tempfile
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError

from . import storage
from .agents.llm_client import list_models, test_connection
from .agents.paper_studio import DISCIPLINES, list_venues
from .agents.pipelines import CASE_GALLERY, NOVIX_FIVE_AGENTS, WORKFLOW_MODES
from .agents.runtime import execute_conversation_turn, resume_research
from .agents import (
    background,
    brainstorm,
    claim_entailment,
    cli_agents,
    council,
    data_profiler,
    diagnostics_update,
    discovery,
    exploration,
    harness,
    hypothesis_engine,
    infra,
    licensing,
    literature,
    lit_library,
    mcp_manager,
    missions,
    onboarding_demo,
    orchestrator,
    paper_audit,
    paper_studio,
    plan_weave,
    privacy,
    project_archive,
    project_hub,
    pub_figure,
    replication,
    replication_audit,
    replication_research,
    research_diagnostics,
    self_healing_repro,
    stats_engine,
)
from .agents.tools import ToolExecutor
from .config import (
    APP_ROOT,
    DATA_ROOT,
    DATA_ROOT_FINGERPRINT,
    IMAGE_HISTORY_DIR,
    IS_FROZEN,
    AppConfig,
    ChatModelConfig,
    PrivacyConfig,
    detect_hardware,
    detect_suggested_skill_dirs,
    load_config,
    normalize_base_url,
    public_config_dict,
    resolve_external_python,
    resolve_model_profile,
    save_config,
)
from .files.volume_parser import inspect_numpy_array, parse_medical_volume, seed_scientific_samples
from .files.workspace_fs import (
    create_workspace_zip,
    delete_workspace_path,
    export_markdown_bytes,
    issue_file_ticket,
    list_workspace_tree,
    read_workspace_file,
    resolve_safe_path,
    verify_file_ticket,
    write_workspace_file,
)
from .media.image_queue import (
    IMAGE_TEMPLATES,
    submit_image_job,
    update_gallery_svg,
    vectorize_gallery_image,
)
from .presentation.generator import build_presentation
from .presentation.preview import render_pptx_preview
from .skills.importer import inspect_skill_zip, install_from_preview, pull_github_preview, store_preview
from .skills.manager import (
    get_skill_detail,
    list_all_skills,
    mount_skill_directory,
    set_skill_enabled,
    unmount_skill_directory,
)
from .sse.bus import event_bus
from .terminal.ws_shell import handle_terminal_ws

@asynccontextmanager
async def lifespan(app: FastAPI):
    storage.init_db()
    load_config()
    async with background.service():
        yield


app = FastAPI(title="ProbeLab Scientific Research Agent", version="1.1.0", lifespan=lifespan)

app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1", "localhost", "testserver"])


def _local_origin(origin: str | None) -> bool:
    return origin is None or bool(re.fullmatch(r"http://(?:localhost|127\.0\.0\.1)(?::\d+)?", origin))


@app.middleware("http")
async def restrict_origin(request: Request, call_next):
    if not _local_origin(request.headers.get("origin")):
        return Response("Local requests only", status_code=403)
    response = await call_next(request)
    if "/files/raw" in request.url.path or request.url.path == "/api/files/ticket-read":
        response.headers["Content-Security-Policy"] = "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:"
        response.headers["X-Content-Type-Options"] = "nosniff"
    return response


# ---- Health & Meta ----

@app.get("/api/health")
def api_health() -> dict[str, Any]:
    cfg = load_config()
    hw = detect_hardware()
    return {
        "ok": True,
        "app": "probelab",
        "version": app.version,
        "frozen": IS_FROZEN,
        "data_root_fingerprint": DATA_ROOT_FINGERPRINT,
        "research_loop": True,
        "research_tree": True,
        "scheduling": True,
        "replication": True,
        "brainstorm": True,
        "multi_model_council": True,
        "cli_agents": True,
        "cli_bridge": True,
        "privacy_shield": True,
        "privacy_mode": cfg.privacy.mode,
        "model_pool_count": len(cfg.model_pool),
        "cli_agents_count": len(cfg.cli_agents),
        "lab_v2": True,
        "instance": DATA_ROOT.name if DATA_ROOT in (APP_ROOT / "runtime" / "preview", APP_ROOT / "runtime" / "research") else "main",
        "hardware": hw,
        "capabilities": {
            "offline_replication": True,
            "external_python": bool(resolve_external_python()),
            "cuda": bool(hw.get("gpu_available")),
            "chat_model_configured": bool(
                cfg.chat.api_key.strip() or (privacy.is_local_url(cfg.chat.base_url) and cfg.chat.model.strip())
            ),
        },
        "has_chat_api_key": bool(cfg.chat.api_key.strip()),
        "has_local_chat_model": bool(privacy.is_local_url(cfg.chat.base_url) and cfg.chat.model.strip()),
        "chat_model": cfg.chat.model,
        "image_model": cfg.image.model,
    }


@app.get("/api/meta")
def api_meta() -> dict[str, Any]:
    return {
        "capabilities": {
            "literature_library": True,
            "hypothesis_engine": True,
            "precedent_check": True,
            "stats_engine": True,
            "pub_figure": True,
            "self_healing_repro": True,
            "claim_entailment": True,
            "commercial_onboarding": True,
            "project_archive": True,
            "offline_licensing": True,
        },
        "workflow_modes": WORKFLOW_MODES,
        "case_gallery": CASE_GALLERY,
        "five_agents": NOVIX_FIVE_AGENTS,
        "disciplines": DISCIPLINES,
        "image_templates": IMAGE_TEMPLATES,
        "hardware": detect_hardware(),
        "suggested_skill_dirs": detect_suggested_skill_dirs(),
    }


# ---- Settings & Models ----

class ConfigPatch(BaseModel):
    chat: dict[str, Any] | None = None
    image: dict[str, Any] | None = None
    tool_model: dict[str, Any] | None = None
    appearance: dict[str, Any] | None = None
    model_pool: list[dict[str, Any]] | None = None
    cli_agents: list[dict[str, Any]] | None = None
    privacy: dict[str, Any] | None = None
    default_workspace: str | None = None
    theme: str | None = None
    locale: str | None = None


@app.get("/api/config")
def api_get_config() -> dict[str, Any]:
    return {
        "config": public_config_dict(load_config()),
        "suggested_skill_dirs": detect_suggested_skill_dirs(),
    }


@app.put("/api/config")
def api_update_config(patch: ConfigPatch) -> dict[str, Any]:
    cfg = load_config()
    merged = cfg.model_dump()
    if patch.chat:
        for k in ("provider_type", "base_url", "model", "context_window", "temperature", "max_turns"):
            if k in patch.chat and patch.chat[k] is not None:
                merged["chat"][k] = patch.chat[k]
        if patch.chat.get("api_key"):
            merged["chat"]["api_key"] = str(patch.chat["api_key"]).strip()
    if patch.image:
        for k in ("use_chat_credentials", "base_url", "model", "default_size", "default_count"):
            if k in patch.image and patch.image[k] is not None:
                merged["image"][k] = patch.image[k]
        if patch.image.get("api_key"):
            merged["image"]["api_key"] = str(patch.image["api_key"]).strip()
    if patch.default_workspace is not None:
        ws = patch.default_workspace.strip()
        if not ws:
            raise HTTPException(status_code=400, detail="默认工作区目录不能为空。")
        merged["default_workspace"] = ws
    if patch.theme is not None:
        if patch.theme not in {"dark", "light", "system"}:
            raise HTTPException(status_code=400, detail="无效的主题模式（仅支持 light / dark / system）。")
        merged["theme"] = patch.theme
    if patch.locale is not None:
        if patch.locale not in {"zh-CN", "en-US"}:
            raise HTTPException(status_code=400, detail="无效的语言设置（仅支持 zh-CN / en-US）。")
        merged["locale"] = patch.locale
    if patch.appearance:
        for k in (
            "preset",
            "accent_color",
            "surface_tint",
            "custom_bg",
            "font_scale",
            "splash_enabled",
            "brand_name",
            "hero_slogan",
        ):
            if k in patch.appearance and patch.appearance[k] is not None:
                merged["appearance"][k] = patch.appearance[k]
    if patch.model_pool is not None:
        existing_keys = {mp.id: mp.api_key for mp in cfg.model_pool}
        next_pool: list[dict[str, Any]] = []
        for item in patch.model_pool:
            if not isinstance(item, dict):
                continue
            pid = str(item.get("id") or "").strip()
            if not pid:
                continue
            entry = {
                "id": pid,
                "name": str(item.get("name") or pid).strip(),
                "vendor": str(item.get("vendor") or "custom").strip(),
                "provider_type": item.get("provider_type") or "openai",
                "base_url": normalize_base_url(str(item.get("base_url") or "https://api.openai.com/v1")),
                "api_key": (
                    str(item["api_key"]).strip()
                    if item.get("api_key") is not None and str(item.get("api_key")).strip()
                    else ("" if item.get("clear_api_key") else existing_keys.get(pid, ""))
                ),
                "model": str(item.get("model") or "gpt-4o").strip(),
                "role_hint": str(item.get("role_hint") or "综合科研推演与交叉核验").strip(),
                "temperature": float(item.get("temperature", 0.35)),
                "context_window": int(item.get("context_window", 128000)),
                "enabled": bool(item.get("enabled", True)),
                "is_local": bool(item.get("is_local", False)) or privacy.is_local_url(str(item.get("base_url") or "")),
            }
            next_pool.append(entry)
        merged["model_pool"] = next_pool
    if patch.cli_agents is not None:
        existing_cli_keys = {a.id: a.api_key for a in cfg.cli_agents}
        next_cli: list[dict[str, Any]] = []
        for item in patch.cli_agents:
            if not isinstance(item, dict):
                continue
            cid = str(item.get("id") or "").strip()
            if not cid:
                continue
            raw_models = item.get("models")
            models_list = (
                [str(m).strip() for m in raw_models if str(m).strip()]
                if isinstance(raw_models, list)
                else [m.strip() for m in str(raw_models or "").split(",") if m.strip()]
            )
            raw_args = item.get("extra_args")
            args_list = [str(a).strip() for a in raw_args if str(a).strip()] if isinstance(raw_args, list) else []
            raw_env = item.get("extra_env") if isinstance(item.get("extra_env"), dict) else {}
            entry = {
                "id": cid,
                "name": str(item.get("name") or cid).strip(),
                "kind": item.get("kind") or "custom",
                "executable": str(item.get("executable") or "").strip(),
                "enabled": bool(item.get("enabled", True)),
                "default_model": str(item.get("default_model") or "").strip(),
                "models": models_list,
                "permission_mode": item.get("permission_mode") or "workspace",
                "effort": item.get("effort") or "high",
                "role_hint": str(item.get("role_hint") or "本机 CLI 全能科研执行与专业计算工具调用").strip(),
                "api_key": (
                    str(item["api_key"]).strip()
                    if item.get("api_key") is not None and str(item.get("api_key")).strip()
                    else ("" if item.get("clear_api_key") else existing_cli_keys.get(cid, ""))
                ),
                "api_key_env": str(item.get("api_key_env") or "").strip(),
                "base_url": str(item.get("base_url") or "").strip(),
                "base_url_env": str(item.get("base_url_env") or "").strip(),
                "extra_args": args_list,
                "extra_env": {str(k).strip(): str(v) for k, v in raw_env.items() if str(k).strip()},
                "command_template": str(item.get("command_template") or "").strip(),
                "timeout_sec": int(item.get("timeout_sec", 600)),
                "is_local": bool(item.get("is_local", False)),
            }
            next_cli.append(entry)
        merged["cli_agents"] = next_cli
    if patch.tool_model:
        for k in ("enabled", "profile_id", "use_for_titles", "use_for_knowledge_distill", "use_for_side_chat", "use_for_plan_revise"):
            if k in patch.tool_model and patch.tool_model[k] is not None:
                merged["tool_model"][k] = patch.tool_model[k]
    if patch.privacy:
        for k in (
            "mode",
            "send_no_train_headers",
            "mask_file_paths",
            "mask_pii",
            "mask_bio_sequences",
            "mask_smiles",
            "mask_custom_terms",
            "obfuscate_numbers",
            "restore_in_response",
            "custom_terms",
        ):
            if k in patch.privacy and patch.privacy[k] is not None:
                merged["privacy"][k] = patch.privacy[k]
    try:
        validated = AppConfig.model_validate(merged)
    except ValidationError as exc:
        first_err = exc.errors()[0] if exc.errors() else {"msg": str(exc)}
        loc = ".".join(str(x) for x in first_err.get("loc", ()))
        raise HTTPException(status_code=400, detail=f"配置项无效 ({loc}): {first_err.get('msg')}") from exc
    save_config(validated)
    return {"config": public_config_dict(validated)}


class FetchModelsReq(BaseModel):
    target: str = "chat"
    base_url: str | None = None
    api_key: str | None = None
    provider_type: str | None = None


@app.post("/api/models/list")
async def api_list_models(req: FetchModelsReq) -> dict[str, Any]:
    cfg = load_config()
    if req.target == "image":
        if req.base_url or req.api_key or not cfg.image.use_chat_credentials:
            base_url = (req.base_url or "").strip() or cfg.image.base_url
            api_key = (req.api_key or "").strip() or (
                cfg.image.api_key if not cfg.image.use_chat_credentials else cfg.chat.api_key
            )
            ptype = req.provider_type or "openai"
        else:
            base_url = cfg.chat.base_url
            api_key = cfg.chat.api_key
            ptype = req.provider_type or cfg.chat.provider_type
    else:
        base_url = (req.base_url or "").strip() or cfg.chat.base_url
        api_key = (req.api_key or "").strip() or cfg.chat.api_key
        ptype = req.provider_type or cfg.chat.provider_type
    try:
        models = await list_models(base_url, api_key, ptype)
        return {"models": models, "count": len(models)}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/models/test")
async def api_test_model() -> dict[str, Any]:
    try:
        return await test_connection(load_config().chat)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class TestPoolModelReq(BaseModel):
    profile_id: str | None = None
    provider_type: str | None = None
    base_url: str | None = None
    api_key: str | None = None
    model: str | None = None


@app.post("/api/models/pool/test")
async def api_test_pool_model(req: TestPoolModelReq) -> dict[str, Any]:
    cfg = load_config()
    if req.profile_id:
        resolved = resolve_model_profile(cfg, req.profile_id)
        if not resolved:
            raise HTTPException(status_code=404, detail="未在多模型池中找到该模型配置。")
        chat_cfg, _ = resolved
        if req.base_url:
            chat_cfg.base_url = normalize_base_url(req.base_url)
        if req.api_key and req.api_key.strip():
            chat_cfg.api_key = req.api_key.strip()
        if req.model:
            chat_cfg.model = req.model.strip()
    else:
        chat_cfg = ChatModelConfig(
            provider_type="anthropic" if req.provider_type == "anthropic" else "openai",
            base_url=normalize_base_url(req.base_url or "https://api.openai.com/v1"),
            api_key=(req.api_key or "").strip(),
            model=(req.model or "gpt-4o").strip(),
        )
    try:
        return await test_connection(chat_cfg)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class PrivacyPreviewReq(BaseModel):
    text: str = Field(..., min_length=1, max_length=8000)
    target_url: str = "https://api.openai.com/v1"
    privacy: dict[str, Any] | None = None


@app.post("/api/privacy/preview")
def api_privacy_preview(req: PrivacyPreviewReq) -> dict[str, Any]:
    cfg = load_config()
    if req.privacy:
        try:
            merged = {**cfg.privacy.model_dump(), **req.privacy}
            pcfg = PrivacyConfig.model_validate(merged)
        except ValidationError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
    else:
        pcfg = cfg.privacy
    return privacy.preview_sanitization(req.text, pcfg, req.target_url)


@app.get("/api/privacy/audits")
def api_privacy_audits(limit: int = Query(default=20, ge=1, le=40)) -> dict[str, Any]:
    cfg = load_config()
    return {"mode": cfg.privacy.mode, "audits": privacy.get_recent_audits(limit)}


# ---- External CLI Agents & ProbeLab Scientific Tool Bridge ----

@app.get("/api/cli-agents")
def api_list_cli_agents(refresh: bool = False) -> dict[str, Any]:
    return {"agents": cli_agents.list_detected_agents(force_refresh=refresh)}


@app.post("/api/cli-agents/refresh")
def api_refresh_cli_agents() -> dict[str, Any]:
    return {"agents": cli_agents.list_detected_agents(force_refresh=True)}


class TestCliAgentReq(BaseModel):
    agent_id: str
    run_prompt: bool = False


@app.post("/api/cli-agents/test")
async def api_test_cli_agent(req: TestCliAgentReq) -> dict[str, Any]:
    cfg = load_config()
    agent = cli_agents.get_cli_agent(cfg, req.agent_id)
    if not agent:
        raise HTTPException(status_code=404, detail="未找到指定的 CLI 智能体配置。")
    info = cli_agents.detect_agent(agent, force_refresh=True)
    if not info.get("detected"):
        raise HTTPException(status_code=400, detail=f"未在本机找到 `{agent.name}` 可执行程序。提示：{info.get('install_hint') or '请填写绝对路径'}")
    if not req.run_prompt:
        return {
            "ok": True,
            "agent_id": agent.id,
            "name": agent.name,
            "resolved_path": info["resolved_path"],
            "version": info["version"],
            "has_api_key": info["has_api_key"],
        }
    try:
        res = await cli_agents.run_cli_agent(
            agent=agent,
            prompt="Reply with exactly one word: PROBELAB_CLI_OK",
            cwd=cfg.default_workspace,
            permission_override="ask",
            include_bridge=False,
            privacy=cfg.privacy,
            timeout_sec=45,
        )
        if res.error and not res.text:
            raise HTTPException(status_code=400, detail=res.error)
        return {
            "ok": True,
            "agent_id": agent.id,
            "name": agent.name,
            "reply": res.text[:200],
            "exit_code": res.exit_code,
            "elapsed_ms": res.elapsed_ms,
        }
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/bridge/context")
def api_bridge_context(project_id: str = "default", conversation_id: str = "") -> dict[str, Any]:
    """Local bridge endpoint allowing external CLI agents to inspect ProbeLab project & brainstorm state."""
    proj = storage.get_project(project_id)
    bs_sessions = brainstorm.list_sessions(project_id=project_id)[:3]
    exp_space = exploration.read(project_id) if proj else {"nodes": [], "profile": {}}
    conv = storage.get_conversation(conversation_id) if conversation_id else None
    files: list[dict[str, Any]] = []
    if conv and Path(conv["cwd"]).is_dir():
        files = list_workspace_tree(conv["cwd"], "")[:40]
    return {
        "project": proj,
        "conversation": {"id": conv["id"], "title": conv["title"], "cwd": conv["cwd"]} if conv else None,
        "brainstorms": [
            {
                "id": s["id"],
                "title": s["title"],
                "topic": s["topic"],
                "stage": s["stage"],
                "selected_direction_id": s["selected_direction_id"],
                "document_md": s["document_md"][:4000],
            }
            for s in bs_sessions
        ],
        "exploration_nodes": [
            {"id": n.get("id"), "title": n.get("title"), "origin": n.get("origin")}
            for n in (exp_space.get("nodes") or [])[:12]
        ],
        "workspace_files": files,
    }


class BridgeLiteratureReq(BaseModel):
    query: str = Field(..., min_length=2, max_length=500)
    sources: list[str] = Field(default_factory=lambda: ["OpenAlex", "arXiv"])
    limit: int = Field(default=6, ge=1, le=20)


@app.post("/api/bridge/literature")
async def api_bridge_literature(req: BridgeLiteratureReq) -> dict[str, Any]:
    """Zero-key academic literature search bridge callable by external CLI agents."""
    cfg = load_config()
    executor = ToolExecutor(cfg.default_workspace)
    return await literature.search(executor, {"query": req.query, "sources": req.sources, "limit": req.limit})


class BridgeArtifactReq(BaseModel):
    conversation_id: str
    path: str


@app.post("/api/bridge/artifacts")
def api_bridge_register_artifact(req: BridgeArtifactReq) -> dict[str, Any]:
    """Allow an external CLI agent / scientific script to surface a generated artifact into ProbeLab UI."""
    conv = storage.get_conversation(req.conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="找不到对应会话。")
    try:
        resolved = resolve_safe_path(conv["cwd"], req.path)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not resolved.is_file():
        raise HTTPException(status_code=404, detail="工作区中不存在该产物文件。")
    rel = resolved.relative_to(Path(conv["cwd"]).resolve()).as_posix()
    from .files.workspace_fs import detect_preview_kind

    part = {
        "id": f"artifact_{rel}",
        "type": "artifact",
        "path": rel,
        "name": resolved.name,
        "preview_kind": detect_preview_kind(resolved),
    }
    event_bus.upsert_part(req.conversation_id, part)
    return {"registered": True, "artifact": part}


class BridgeSanitizeReq(BaseModel):
    text: str = Field(..., min_length=1, max_length=12000)
    target_url: str = "https://api.openai.com/v1"


@app.post("/api/bridge/privacy/sanitize")
def api_bridge_privacy_sanitize(req: BridgeSanitizeReq) -> dict[str, Any]:
    return privacy.preview_sanitization(req.text, load_config().privacy, req.target_url)


# ---- Projects ----

class CreateProjectReq(BaseModel):
    name: str
    cwd: str | None = None
    description: str = ""


class UpdateProjectReq(BaseModel):
    name: str | None = None
    description: str | None = None


@app.get("/api/projects")
def api_list_projects() -> dict[str, Any]:
    return {"projects": storage.list_projects()}


@app.post("/api/projects")
def api_create_project(req: CreateProjectReq) -> dict[str, Any]:
    if not req.name.strip():
        raise HTTPException(status_code=400, detail="项目名称不能为空。")
    return {"project": storage.create_project(req.name, req.cwd, req.description)}


@app.patch("/api/projects/{project_id}")
def api_update_project(project_id: str, req: UpdateProjectReq) -> dict[str, Any]:
    try:
        proj = storage.update_project(project_id, name=req.name, description=req.description)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not proj:
        raise HTTPException(status_code=404, detail="找不到这个科研项目。")
    return {"project": proj}


def _library_project_or_404(project_id: str) -> dict[str, Any]:
    project = storage.get_project(project_id)
    if not project:
        raise HTTPException(status_code=404, detail="找不到这个科研项目。")
    return project


@app.get("/api/projects/{project_id}/library/papers")
def api_library_papers(project_id: str, q: str = "", limit: int = 100) -> dict[str, Any]:
    _library_project_or_404(project_id)
    papers = storage.list_project_papers(project_id, query=q, limit=limit)
    with_abstract = sum(1 for paper in papers if str(paper.get("abstract") or "").strip())
    with_fulltext = sum(
        1
        for paper in papers
        if str(paper.get("fulltext_status") or "") == "indexed"
        or int(paper.get("fulltext_pages") or 0) > 0
        or int(paper.get("page_count") or 0) > 0
    )
    chunk_count = sum(int(paper.get("chunk_count") or 0) for paper in papers)
    fulltext_pages = sum(int(paper.get("fulltext_pages") or 0) for paper in papers)
    return {
        "papers": papers,
        "total": len(papers),
        "stats": {
            "total": len(papers),
            "with_abstract": with_abstract,
            "with_fulltext": with_fulltext,
            "fulltext_pages": fulltext_pages,
            "chunk_count": chunk_count,
        },
    }


@app.post("/api/projects/{project_id}/library/collect")
async def api_library_collect(project_id: str, req: dict[str, Any]) -> dict[str, Any]:
    _library_project_or_404(project_id)
    config = load_config()
    executor = ToolExecutor(config.default_workspace, project_id=project_id)
    try:
        return await lit_library.collect_to_library(project_id, executor, req)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/projects/{project_id}/library/upload-pdf")
async def api_library_upload_pdf(
    project_id: str,
    file: UploadFile = File(...),
    metadata: str = Form(""),
) -> dict[str, Any]:
    _library_project_or_404(project_id)
    try:
        parsed_metadata = json.loads(metadata) if metadata.strip() else {}
        if not isinstance(parsed_metadata, dict):
            raise ValueError("metadata 必须是 JSON 对象。")
        raw = await file.read(lit_library.MAX_PDF_BYTES + 1)
        return await lit_library.ingest_local_pdf(project_id, raw, file.filename or "paper.pdf", parsed_metadata)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/projects/{project_id}/library/import-zotero")
async def api_library_import_zotero(project_id: str) -> dict[str, Any]:
    _library_project_or_404(project_id)
    return await lit_library.import_from_zotero(project_id)


@app.post("/api/projects/{project_id}/library/papers/{paper_id}/fetch-fulltext")
async def api_library_fetch_fulltext(project_id: str, paper_id: str) -> dict[str, Any]:
    _library_project_or_404(project_id)
    try:
        return await lit_library.fetch_fulltext(project_id, paper_id)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/projects/{project_id}/library/papers/{paper_id}/chunks")
def api_library_chunks(
    project_id: str,
    paper_id: str,
    source_scope: str | None = None,
    page: int | None = None,
) -> dict[str, Any]:
    _library_project_or_404(project_id)
    if not storage.get_project_paper(project_id, paper_id):
        raise HTTPException(status_code=404, detail="找不到该项目文献。")
    all_chunks = storage.list_paper_chunks(project_id, paper_id, source_scope=source_scope)
    chunks = all_chunks
    if page is not None and page > 0:
        page_chunks = [chunk for chunk in all_chunks if int(chunk.get("page_number") or 0) == page]
        if page_chunks:
            chunks = page_chunks
    return {"chunks": chunks, "page_number": page, "total": len(chunks)}


@app.get("/api/projects/{project_id}/library/papers/{paper_id}/pdf")
def api_library_pdf(project_id: str, paper_id: str) -> FileResponse:
    _library_project_or_404(project_id)
    path = lit_library.get_pdf_path(project_id, paper_id)
    if not path:
        raise HTTPException(status_code=404, detail="该文献尚未保存本地 PDF。")
    return FileResponse(path, media_type="application/pdf", filename=path.name)


@app.delete("/api/projects/{project_id}/library/papers/{paper_id}")
def api_library_delete_paper(project_id: str, paper_id: str) -> dict[str, Any]:
    _library_project_or_404(project_id)
    deleted = storage.delete_project_paper(project_id, paper_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="找不到该项目文献。")
    return {"deleted": True, "paper_id": paper_id}


@app.post("/api/projects/{project_id}/library/query")
async def api_library_query(project_id: str, req: dict[str, Any]) -> dict[str, Any]:
    _library_project_or_404(project_id)
    query = str(req.get("query") or req.get("question") or "").strip()
    if not query:
        raise HTTPException(status_code=400, detail="请输入文献库检索问题。")
    raw_limit = req.get("limit") if req.get("limit") is not None else req.get("top_k")
    return await lit_library.query_library(
        project_id,
        query,
        limit=int(raw_limit or 20),
        paper_ids=req.get("paper_ids") if isinstance(req.get("paper_ids"), list) else None,
        use_rcs=bool(req.get("use_rcs", True)),
    )


@app.get("/api/projects/{project_id}/library/matrices")
def api_library_matrices(project_id: str, limit: int = 50) -> dict[str, Any]:
    _library_project_or_404(project_id)
    matrices = [
        lit_library.enrich_matrix(project_id, matrix)
        for matrix in storage.list_literature_matrices(project_id, limit=limit)
    ]
    return {"matrices": matrices}


@app.post("/api/projects/{project_id}/library/matrices/generate")
async def api_library_generate_matrix(project_id: str, req: dict[str, Any]) -> dict[str, Any]:
    _library_project_or_404(project_id)
    return await lit_library.generate_matrix(
        project_id,
        paper_ids=req.get("paper_ids") if isinstance(req.get("paper_ids"), list) else None,
        title=str(req.get("title") or "文献对比矩阵"),
        columns=req.get("columns") if isinstance(req.get("columns"), list) else None,
    )


@app.get("/api/projects/{project_id}/library/bibtex")
def api_library_bibtex(project_id: str, format: str = "bib") -> Any:
    _library_project_or_404(project_id)
    bib = lit_library.export_bibtex(project_id)
    if str(format or "").strip().lower() == "json":
        return {"project_id": project_id, "bibtex": bib}
    return Response(
        content=bib.encode("utf-8"),
        media_type="application/x-bibtex; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="library.bib"'},
    )


@app.get("/api/projects/{project_id}/library/hypotheses")
def api_library_list_hypotheses(
    project_id: str,
    status: str | None = None,
    limit: int = 100,
) -> dict[str, Any]:
    _library_project_or_404(project_id)
    hypotheses = storage.list_research_hypotheses(project_id, status=status, limit=limit)
    return {"hypotheses": hypotheses, "total": len(hypotheses)}


@app.post("/api/projects/{project_id}/library/hypotheses/generate")
async def api_library_generate_hypotheses(
    project_id: str,
    req: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    _library_project_or_404(project_id)
    try:
        return await hypothesis_engine.generate_hypotheses(
            project_id,
            topic=str(req.get("topic") or "").strip(),
            focus=str(req.get("focus") or "").strip(),
            paper_ids=req.get("paper_ids") if isinstance(req.get("paper_ids"), list) else None,
            count=int(req.get("count") or 3),
            run_precedent_check=bool(req.get("run_precedent_check", True)),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/projects/{project_id}/library/hypotheses/pairwise-review")
async def api_library_pairwise_review_hypotheses(
    project_id: str,
    req: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    _library_project_or_404(project_id)
    raw_ids = req.get("hypothesis_ids")
    hypothesis_ids = [str(item) for item in raw_ids] if isinstance(raw_ids, list) else []
    raw_profiles = req.get("profile_ids")
    profile_ids = [str(item) for item in raw_profiles] if isinstance(raw_profiles, list) else None
    try:
        return await hypothesis_engine.pairwise_review_hypotheses(
            project_id,
            hypothesis_ids=hypothesis_ids,
            profile_ids=profile_ids,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.patch("/api/projects/{project_id}/library/hypotheses/{hypothesis_id}")
def api_library_update_hypothesis(
    project_id: str,
    hypothesis_id: str,
    req: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    _library_project_or_404(project_id)
    if not storage.get_research_hypothesis(project_id, hypothesis_id):
        raise HTTPException(status_code=404, detail="找不到该项目假说卡。")
    patch_fields = {
        k: v
        for k, v in (req or {}).items()
        if k
        in {
            "title",
            "gap_summary",
            "hypothesis_statement",
            "mechanism_rationale",
            "status",
            "feasibility",
            "falsification_test",
            "novelty_verdict",
        }
    }
    try:
        updated = storage.update_research_hypothesis(project_id, hypothesis_id, **patch_fields)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    if not updated:
        raise HTTPException(status_code=404, detail="找不到该项目假说卡。")
    return {"ok": True, "hypothesis": updated}


@app.delete("/api/projects/{project_id}/library/hypotheses/{hypothesis_id}")
def api_library_delete_hypothesis(project_id: str, hypothesis_id: str) -> dict[str, Any]:
    _library_project_or_404(project_id)
    deleted = storage.delete_research_hypothesis(project_id, hypothesis_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="找不到该项目假说卡。")
    return {"deleted": True, "hypothesis_id": hypothesis_id}


@app.post("/api/projects/{project_id}/library/hypotheses/{hypothesis_id}/handoff-prompt")
def api_library_hypothesis_handoff_prompt(project_id: str, hypothesis_id: str) -> dict[str, Any]:
    _library_project_or_404(project_id)
    hyp = storage.get_research_hypothesis(project_id, hypothesis_id)
    if not hyp:
        raise HTTPException(status_code=404, detail="找不到该项目假说卡。")
    return {
        "ok": True,
        "hypothesis_id": hypothesis_id,
        "prompt": hypothesis_engine.build_experiment_handoff_prompt(hyp),
        "workflow_mode": "ideation",
    }


@app.post("/api/projects/{project_id}/library/precedent-check")
async def api_library_precedent_check(
    project_id: str,
    req: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    _library_project_or_404(project_id)
    idea_text = str(req.get("idea_text") or req.get("idea") or req.get("hypothesis_statement") or "").strip()
    sources = req.get("sources") if isinstance(req.get("sources"), list) else None
    try:
        return await hypothesis_engine.run_standalone_precedent_check(
            project_id,
            idea_text=idea_text,
            title=str(req.get("title") or "").strip(),
            hypothesis_id=str(req.get("hypothesis_id") or "").strip(),
            sources=sources,
            limit=int(req.get("limit") or 8),
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/projects/{project_id}/library/precedent-checks")
def api_library_list_precedent_checks(
    project_id: str,
    hypothesis_id: str | None = None,
    limit: int = 50,
) -> dict[str, Any]:
    _library_project_or_404(project_id)
    checks = storage.list_precedent_checks(project_id, hypothesis_id=hypothesis_id, limit=limit)
    return {"checks": checks, "total": len(checks)}


# ---- Conversations & Messages ----

@app.get("/api/projects/{project_id}/exploration")
def get_exploration(project_id: str):
    if not storage.get_project(project_id):
        raise HTTPException(404, "找不到这个科研项目。")
    return exploration.read(project_id)


@app.get("/api/lab/day-test")
def day_test_summary():
    from .agents.soak_status import latest
    return {"test":latest()}


@app.get("/api/projects/{project_id}/watch")
def get_watch(project_id: str):
    if not storage.get_project(project_id):
        raise HTTPException(404, "找不到这个科研项目。")
    return background.read(project_id)


@app.post("/api/projects/{project_id}/watch")
async def configure_watch(project_id: str, req: background.Schedule):
    if not storage.get_project(project_id):
        raise HTTPException(404, "找不到这个科研项目。")
    try:
        return background.configure(project_id, req)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc


@app.post("/api/projects/{project_id}/watch/refresh")
async def refresh_watch(project_id: str):
    if not storage.get_project(project_id):
        raise HTTPException(404, "找不到这个科研项目。")
    try:
        return await background.refresh(project_id, manual=True)
    except ValueError as exc:
        raise HTTPException(409, str(exc)) from exc


@app.post("/api/projects/{project_id}/exploration")
async def update_exploration(project_id: str, req: exploration.Change):
    if not storage.get_project(project_id):
        raise HTTPException(404, "找不到这个科研项目。")
    try:
        return await exploration.update(project_id, req)
    except ValueError as exc:
        raise HTTPException(400, str(exc)) from exc
    except exploration.Conflict as exc:
        raise HTTPException(409, str(exc)) from exc


class CreateConversationReq(BaseModel):
    title: str = "未命名科研任务"
    project_id: str = "default"
    workspace_mode: str = "focused"
    workflow_mode: str = "auto_pilot"
    execution_style: str = "auto"
    topology: str = "single"
    compute_target: str = "cpu"
    model: str = ""
    cwd: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class UpdateConversationReq(BaseModel):
    project_id: str | None = None
    title: str | None = None
    workspace_mode: str | None = None
    workflow_mode: str | None = None
    execution_style: str | None = None
    topology: str | None = None
    compute_target: str | None = None
    model: str | None = None
    metadata: dict[str, Any] | None = None


class BatchDeleteReq(BaseModel):
    ids: list[str]


class SendMessageReq(BaseModel):
    text: str
    mode_params: dict[str, Any] = Field(default_factory=dict)
    attachments: list[str] = Field(default_factory=list)
    explicit_skills: list[str] = Field(default_factory=list)


@app.get("/api/conversations")
def api_list_conversations(project_id: str | None = None, search: str = "") -> dict[str, Any]:
    rows = storage.list_conversations(project_id=project_id, search=search)
    for row in rows:
        run = event_bus.get_run(row["id"])
        row["running"] = run is not None
        approvals = event_bus.pending_approvals(row["id"]) if run else []
        row["needs_input"] = len(approvals) > 0
        row["pending_approvals"] = len(approvals)
    return {"conversations": rows}


@app.post("/api/conversations")
def api_create_conversation(req: CreateConversationReq) -> dict[str, Any]:
    conv = storage.create_conversation(
        title=req.title,
        project_id=req.project_id,
        workspace_mode=req.workspace_mode,
        workflow_mode=req.workflow_mode,
        execution_style=req.execution_style,
        topology=req.topology,
        compute_target=req.compute_target,
        model=req.model or "",
        cwd=req.cwd,
        metadata=req.metadata,
    )
    conv["running"] = False
    return {"conversation": conv}


@app.get("/api/conversations/{conversation_id}")
def api_get_conversation(conversation_id: str) -> dict[str, Any]:
    conv = storage.get_conversation(conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="未找到对应会话，请刷新列表后重试。")
    conv["running"] = event_bus.get_run(conversation_id) is not None
    return {"conversation": conv, "messages": storage.list_messages(conversation_id)}


@app.patch("/api/conversations/{conversation_id}")
def api_update_conversation(conversation_id: str, req: UpdateConversationReq) -> dict[str, Any]:
    updates = {k: v for k, v in req.model_dump().items() if v is not None}
    if "title" in updates:
        cleaned = str(updates["title"]).strip()
        if not cleaned:
            raise HTTPException(status_code=400, detail="会话标题不能为空。")
        updates["title"] = cleaned[:120]
    conv = storage.update_conversation(conversation_id, **updates)
    if not conv:
        raise HTTPException(status_code=404, detail="未找到对应会话，请刷新列表后重试。")
    conv["running"] = event_bus.get_run(conversation_id) is not None
    return {"conversation": conv}


@app.post("/api/conversations/batch-delete")
async def api_batch_delete_conversations(req: BatchDeleteReq) -> dict[str, Any]:
    for cid in req.ids:
        if event_bus.get_run(cid):
            raise HTTPException(409, "请先停止运行中的任务，再删除会话。")
    deleted = storage.delete_conversations(req.ids)
    return {"deleted": deleted}


@app.post("/api/conversations/{conversation_id}/messages")
async def api_send_message(conversation_id: str, req: SendMessageReq) -> dict[str, Any]:
    try:
        return await execute_conversation_turn(
            conversation_id=conversation_id,
            user_text=req.text,
            mode_params=req.mode_params,
            attachments=req.attachments,
            explicit_skills=req.explicit_skills,
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/conversations/{conversation_id}/stop")
async def api_stop_conversation(conversation_id: str) -> dict[str, Any]:
    cancelled = event_bus.cancel_run(conversation_id)
    return {"stopped": cancelled}


# ---- Round 5A: Alma-Inspired Scientific Harness Endpoints ----

class SteerReq(BaseModel):
    text: str = Field(..., min_length=1, max_length=1500)


class ResolveRefsReq(BaseModel):
    uris: list[str] = Field(default_factory=list)
    full: bool = False


class SideChatReq(BaseModel):
    question: str = Field(..., min_length=1, max_length=4000)
    history: list[dict[str, str]] = Field(default_factory=list)
    model_profile_id: str = ""


@app.get("/api/harness/dispatch")
def api_harness_dispatch() -> dict[str, Any]:
    return harness.get_dispatch_snapshot()


@app.get("/api/references/search")
def api_search_references(
    project_id: str = "default",
    conversation_id: str = "",
    query: str = "",
    kind: str = "all",
    limit: int = 28,
) -> dict[str, Any]:
    items = harness.search_references(
        project_id=project_id,
        conversation_id=conversation_id,
        query=query,
        kind=kind,
        limit=limit,
    )
    return {"items": items, "count": len(items)}


@app.post("/api/references/resolve")
def api_resolve_references(req: ResolveRefsReq) -> dict[str, Any]:
    resolved = [r for u in req.uris[:20] if (r := harness.resolve_reference(u, full=req.full)) is not None]
    return {"items": resolved, "count": len(resolved)}


@app.get("/api/conversations/{conversation_id}/context-usage")
def api_conversation_context_usage(conversation_id: str) -> dict[str, Any]:
    try:
        return harness.compute_context_usage(conversation_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/conversations/{conversation_id}/steer")
def api_steer_conversation(conversation_id: str, req: SteerReq) -> dict[str, Any]:
    if not event_bus.get_run(conversation_id):
        raise HTTPException(status_code=409, detail="当前会话没有正在运行的任务，可直接发送普通消息。")
    ok = event_bus.add_steer(conversation_id, req.text)
    return {"ok": ok}


@app.post("/api/conversations/{conversation_id}/side-chat")
async def api_conversation_side_chat(conversation_id: str, req: SideChatReq) -> dict[str, Any]:
    try:
        return await harness.run_side_chat(
            conversation_id=conversation_id,
            question=req.question,
            history=req.history,
            model_profile_id=req.model_profile_id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except privacy.PrivacyBlockedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/conversations/{conversation_id}/changes")
def api_conversation_changes(conversation_id: str) -> dict[str, Any]:
    try:
        return harness.get_workspace_changes(conversation_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# ---- Round 5B: Lead Multi-Agent Orchestrator, Blind-Review Isolation, Boards & Handoff ----

class ToggleLeadReq(BaseModel):
    enabled: bool = True
    goal: str = ""


class SpawnLeadChildReq(BaseModel):
    title: str = Field(..., min_length=1, max_length=120)
    brief: str = Field(default="", max_length=4000)
    runtime_kind: str = "native"
    engine_id: str = "primary"
    model: str = ""
    effort: str = "high"
    permission_mode: str = "workspace"
    isolated: bool = False
    auto_run: bool = True


class HandoffReq(BaseModel):
    target_runtime_kind: str = "native"
    target_engine_id: str = "primary"
    target_model: str = ""
    target_effort: str = "high"
    permission_mode: str = "workspace"
    note: str = ""
    isolated: bool = False
    auto_run: bool = False


class CreateBoardReq(BaseModel):
    project_id: str = "default"
    title: str = Field(default="科研任务看板", min_length=1, max_length=120)
    description: str = ""
    auto_run: bool = False
    max_parallel: int = 2
    default_runtime_kind: str = "native"
    default_engine_id: str = "primary"


class UpdateBoardReq(BaseModel):
    title: str | None = None
    description: str | None = None
    auto_run: bool | None = None
    max_parallel: int | None = None
    default_runtime_kind: str | None = None
    default_engine_id: str | None = None


class CreateBoardCardReq(BaseModel):
    title: str = Field(..., min_length=1, max_length=160)
    brief: str = ""
    column_status: str = "todo"
    runtime_kind: str = "native"
    engine_id: str = "primary"
    model: str = ""
    effort: str = "high"
    isolated: bool = False
    conversation_id: str = ""


class UpdateBoardCardReq(BaseModel):
    title: str | None = None
    brief: str | None = None
    column_status: str | None = None
    runtime_kind: str | None = None
    engine_id: str | None = None
    model: str | None = None
    effort: str | None = None
    isolated: bool | None = None
    last_summary: str | None = None
    order_index: int | None = None


class RunBoardCardReq(BaseModel):
    extra_note: str = ""
    permission_mode: str = "workspace"


class CardFeedbackReq(BaseModel):
    feedback: str = Field(..., min_length=1, max_length=3000)


class ReviewBoardCardReq(BaseModel):
    passed: bool
    notes: str = ""


class RunReadyBoardReq(BaseModel):
    card_ids: list[str] = Field(default_factory=list)
    confirmed: bool = False
    permission_mode: str = "workspace"


@app.post("/api/conversations/{conversation_id}/lead")
def api_toggle_lead_mode(conversation_id: str, req: ToggleLeadReq) -> dict[str, Any]:
    try:
        return orchestrator.toggle_lead_mode(conversation_id, enabled=req.enabled, goal=req.goal)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.get("/api/conversations/{conversation_id}/lead")
def api_get_lead_status(conversation_id: str) -> dict[str, Any]:
    try:
        return orchestrator.get_lead_status(conversation_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/conversations/{conversation_id}/lead/spawn")
async def api_spawn_lead_child(conversation_id: str, req: SpawnLeadChildReq) -> dict[str, Any]:
    try:
        return await orchestrator.spawn_lead_child(
            conversation_id,
            title=req.title,
            brief=req.brief,
            runtime_kind=req.runtime_kind,
            engine_id=req.engine_id,
            model=req.model,
            effort=req.effort,
            permission_mode=req.permission_mode,
            isolated=req.isolated,
            auto_run=req.auto_run,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/conversations/{conversation_id}/handoff")
async def api_handoff_conversation(conversation_id: str, req: HandoffReq) -> dict[str, Any]:
    try:
        return await orchestrator.handoff_conversation(
            conversation_id,
            target_runtime_kind=req.target_runtime_kind,
            target_engine_id=req.target_engine_id,
            target_model=req.target_model,
            target_effort=req.target_effort,
            permission_mode=req.permission_mode,
            note=req.note,
            isolated=req.isolated,
            auto_run=req.auto_run,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/boards")
def api_list_boards(project_id: str | None = None) -> dict[str, Any]:
    return {"boards": orchestrator.list_boards_synced(project_id=project_id)}


@app.post("/api/boards")
def api_create_board(req: CreateBoardReq) -> dict[str, Any]:
    b = storage.create_board(**req.model_dump())
    return {"board": orchestrator.get_board_synced(b["id"])}


@app.get("/api/boards/{board_id}")
def api_get_board(board_id: str) -> dict[str, Any]:
    try:
        return {"board": orchestrator.get_board_synced(board_id)}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.patch("/api/boards/{board_id}")
def api_update_board(board_id: str, req: UpdateBoardReq) -> dict[str, Any]:
    updated = storage.update_board(board_id, **req.model_dump(exclude_none=True))
    if not updated:
        raise HTTPException(status_code=404, detail="找不到该科研看板。")
    return {"board": orchestrator.get_board_synced(board_id)}


@app.delete("/api/boards/{board_id}")
def api_delete_board(board_id: str) -> dict[str, Any]:
    return {"deleted": storage.delete_board(board_id)}


@app.post("/api/boards/{board_id}/cards")
def api_create_board_card(board_id: str, req: CreateBoardCardReq) -> dict[str, Any]:
    try:
        return orchestrator.create_board_card_guarded(board_id, req.model_dump())
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except orchestrator.BoardStateConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.patch("/api/boards/cards/{card_id}")
def api_update_board_card(card_id: str, req: UpdateBoardCardReq) -> dict[str, Any]:
    try:
        return orchestrator.update_board_card_guarded(card_id, req.model_dump(exclude_none=True))
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except orchestrator.BoardStateConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/boards/cards/{card_id}")
def api_delete_board_card(card_id: str) -> dict[str, Any]:
    existing = storage.get_board_card(card_id)
    if not existing:
        raise HTTPException(status_code=404, detail="找不到该任务卡片。")
    deleted = storage.delete_board_card(card_id)
    return {"deleted": deleted, "board": orchestrator.get_board_synced(existing["board_id"])}


@app.post("/api/boards/cards/{card_id}/run")
async def api_run_board_card(card_id: str, req: RunBoardCardReq) -> dict[str, Any]:
    try:
        return await orchestrator.run_board_card(
            card_id,
            extra_note=req.extra_note,
            permission_mode=req.permission_mode,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except orchestrator.BoardStateConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except orchestrator.BoardLaunchError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/boards/cards/{card_id}/review")
def api_review_board_card(card_id: str, req: ReviewBoardCardReq) -> dict[str, Any]:
    try:
        return orchestrator.review_board_card(card_id, passed=req.passed, notes=req.notes)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except orchestrator.BoardStateConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/boards/cards/{card_id}/send")
async def api_send_board_card_feedback(card_id: str, req: CardFeedbackReq) -> dict[str, Any]:
    try:
        return await orchestrator.send_card_feedback(card_id, req.feedback)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except orchestrator.BoardStateConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except orchestrator.BoardLaunchError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/boards/{board_id}/ready-preview")
def api_preview_ready_board_cards(board_id: str) -> dict[str, Any]:
    try:
        return orchestrator.preview_ready_board_cards(board_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/boards/{board_id}/run-ready")
async def api_run_ready_board_cards(board_id: str, req: RunReadyBoardReq) -> dict[str, Any]:
    try:
        return await orchestrator.run_ready_board_cards(
            board_id,
            card_ids=req.card_ids,
            confirmed=req.confirmed,
            permission_mode=req.permission_mode,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except orchestrator.BoardStateConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/boards/{board_id}/gather")
def api_gather_board_threads(board_id: str) -> dict[str, Any]:
    try:
        return orchestrator.gather_active_threads(board_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# ---- Round 5C: Scientific Missions (Sprint Contracts & Independent Blind Evaluations) ----

class CreateMissionReq(BaseModel):
    project_id: str = "default"
    title: str = Field(..., min_length=1, max_length=160)
    objective: str = ""
    template: str = "full_research"
    generator_runtime_kind: str = "native"
    generator_engine_id: str = "primary"
    evaluator_runtime_kind: str = "native"
    evaluator_engine_id: str = "primary"


class UpdateMissionReq(BaseModel):
    title: str | None = None
    objective: str | None = None
    status: str | None = None
    generator_runtime_kind: str | None = None
    generator_engine_id: str | None = None
    evaluator_runtime_kind: str | None = None
    evaluator_engine_id: str | None = None
    shared_summary: str | None = None


class CreateSprintReq(BaseModel):
    title: str = Field(..., min_length=1, max_length=160)
    description: str = ""
    max_attempts: int = 3
    criteria: list[dict[str, Any]] = Field(default_factory=list)


class SaveContractReq(BaseModel):
    criteria: list[dict[str, Any]] = Field(default_factory=list)
    status: str = "agreed"
    note: str = ""
    bump_version: bool = False


class RunSprintReq(BaseModel):
    extra_instruction: str = ""
    permission_mode: str = "workspace"


class EvaluateSprintReq(BaseModel):
    evaluator_model_id: str = ""
    manual_note: str = ""
    force_verdict: str = ""
    mode: str = ""
    expected_contract_id: str = ""
    expected_contract_revision: int | None = None
    expected_attempt_id: str = ""


@app.get("/api/missions/templates")
def api_mission_templates() -> dict[str, Any]:
    return {"templates": missions.MISSION_TEMPLATES}


@app.get("/api/missions")
def api_list_missions(project_id: str | None = None) -> dict[str, Any]:
    return {"missions": missions.list_missions_synced(project_id=project_id)}


@app.post("/api/missions")
def api_create_mission(req: CreateMissionReq) -> dict[str, Any]:
    m = missions.create_mission_from_template(**req.model_dump())
    return {"mission": m}


@app.get("/api/missions/{mission_id}")
def api_get_mission(mission_id: str) -> dict[str, Any]:
    try:
        return {"mission": missions.get_mission_synced(mission_id)}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.patch("/api/missions/{mission_id}")
def api_update_mission(mission_id: str, req: UpdateMissionReq) -> dict[str, Any]:
    updated = storage.update_mission(mission_id, **req.model_dump(exclude_none=True))
    if not updated:
        raise HTTPException(status_code=404, detail="找不到该科研冲刺。")
    return {"mission": missions.get_mission_synced(mission_id)}


@app.delete("/api/missions/{mission_id}")
def api_delete_mission(mission_id: str) -> dict[str, Any]:
    return {"deleted": storage.delete_mission(mission_id)}


@app.post("/api/missions/{mission_id}/sprints")
def api_create_mission_sprint(mission_id: str, req: CreateSprintReq) -> dict[str, Any]:
    if not storage.get_mission(mission_id):
        raise HTTPException(status_code=404, detail="找不到该科研冲刺。")
    sp = storage.create_mission_sprint(
        mission_id=mission_id,
        title=req.title,
        description=req.description,
        max_attempts=req.max_attempts,
        criteria=req.criteria or [
            {"id": "c1", "label": "可核验证据输出", "check": "产出可复现的定量指标或文献溯源", "threshold": "零编造证据", "required": True}
        ],
    )
    return {"sprint": sp, "mission": missions.get_mission_synced(mission_id)}


@app.put("/api/missions/sprints/{sprint_id}/contract")
def api_save_sprint_contract(sprint_id: str, req: SaveContractReq) -> dict[str, Any]:
    sp = storage.get_mission_sprint(sprint_id)
    if not sp:
        raise HTTPException(status_code=404, detail="找不到该冲刺阶段。")
    try:
        normalized = missions._normalize_contract_criteria(req.criteria)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    contract = storage.save_sprint_contract(
        sprint_id=sprint_id,
        criteria=normalized,
        status=req.status,
        note=req.note,
        bump_version=req.bump_version,
    )
    return {"contract": contract, "mission": missions.get_mission_synced(sp["mission_id"])}


@app.post("/api/missions/sprints/{sprint_id}/run")
async def api_run_mission_sprint(sprint_id: str, req: RunSprintReq) -> dict[str, Any]:
    try:
        return await missions.run_sprint_generator(
            sprint_id,
            extra_instruction=req.extra_instruction,
            permission_mode=req.permission_mode,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except missions.MissionStateConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except missions.MissionLaunchError as exc:
        raise HTTPException(status_code=502, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/missions/sprints/{sprint_id}/evaluate")
async def api_evaluate_mission_sprint(sprint_id: str, req: EvaluateSprintReq) -> dict[str, Any]:
    try:
        return await missions.evaluate_sprint_independent(
            sprint_id,
            evaluator_model_id=req.evaluator_model_id,
            manual_note=req.manual_note,
            force_verdict=req.force_verdict,
            mode=req.mode,
            expected_contract_id=req.expected_contract_id,
            expected_contract_revision=req.expected_contract_revision,
            expected_attempt_id=req.expected_attempt_id,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except privacy.PrivacyBlockedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except missions.MissionStateConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---- Round 5C: Scientific Plan Weave (Line-by-Line Protocol Review & DAG Blocks) ----

class CreatePlanReq(BaseModel):
    project_id: str = "default"
    conversation_id: str = ""
    title: str = Field(..., min_length=1, max_length=160)
    goal: str = ""
    plan_md: str = ""
    blocks: list[dict[str, Any]] | None = None


class UpdatePlanReq(BaseModel):
    title: str | None = None
    goal: str | None = None
    status: str | None = None
    plan_md: str | None = None
    blocks: list[dict[str, Any]] | None = None


class AddAnnotationReq(BaseModel):
    line_number: int = Field(..., ge=1)
    comment: str = Field(..., min_length=1, max_length=1000)
    quote: str = ""
    severity: str = "must_fix"


class UpdateAnnotationReq(BaseModel):
    status: str | None = None
    comment: str | None = None


class RevisePlanReq(BaseModel):
    model_profile_id: str = ""
    extra_note: str = ""


class AddPlanBlockReq(BaseModel):
    title: str = Field(..., min_length=1, max_length=140)
    brief: str = ""
    kind: str = "implementation"
    depends_on: list[str] = Field(default_factory=list)
    acceptance_criteria: list[str] = Field(default_factory=list)
    runtime_kind: str = "native"
    engine_id: str = "primary"
    max_review_cycles: int = 2


class ExecuteBlockReq(BaseModel):
    permission_mode: str = "workspace"


class ReviewBlockReq(BaseModel):
    passed: bool
    notes: str = ""


@app.get("/api/plans")
def api_list_plans(project_id: str | None = None) -> dict[str, Any]:
    return {"plans": plan_weave.list_plans_synced(project_id=project_id)}


@app.post("/api/plans")
def api_create_plan(req: CreatePlanReq) -> dict[str, Any]:
    try:
        return {"plan": plan_weave.create_plan(**req.model_dump())}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/plans/{plan_id}")
def api_get_plan(plan_id: str) -> dict[str, Any]:
    try:
        return {"plan": plan_weave.get_plan_synced(plan_id)}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.patch("/api/plans/{plan_id}")
def api_update_plan(plan_id: str, req: UpdatePlanReq) -> dict[str, Any]:
    try:
        return {"plan": plan_weave.update_plan_content(plan_id, **req.model_dump(exclude_none=True))}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/plans/{plan_id}")
def api_delete_plan(plan_id: str) -> dict[str, Any]:
    return {"deleted": storage.delete_research_plan(plan_id)}


@app.post("/api/plans/{plan_id}/annotations")
def api_add_plan_annotation(plan_id: str, req: AddAnnotationReq) -> dict[str, Any]:
    try:
        return plan_weave.add_inline_annotation(plan_id, **req.model_dump())
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.patch("/api/plans/{plan_id}/annotations/{annotation_id}")
def api_update_plan_annotation(plan_id: str, annotation_id: str, req: UpdateAnnotationReq) -> dict[str, Any]:
    try:
        return plan_weave.update_inline_annotation(plan_id, annotation_id, status=req.status, comment=req.comment)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.delete("/api/plans/{plan_id}/annotations/{annotation_id}")
def api_delete_plan_annotation(plan_id: str, annotation_id: str) -> dict[str, Any]:
    try:
        return plan_weave.update_inline_annotation(plan_id, annotation_id, delete=True)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/plans/{plan_id}/revise")
async def api_revise_plan(plan_id: str, req: RevisePlanReq) -> dict[str, Any]:
    try:
        return await plan_weave.revise_plan_from_annotations(
            plan_id,
            model_profile_id=req.model_profile_id,
            extra_note=req.extra_note,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except privacy.PrivacyBlockedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/plans/{plan_id}/blocks")
def api_add_plan_block(plan_id: str, req: AddPlanBlockReq) -> dict[str, Any]:
    try:
        return plan_weave.add_plan_block(plan_id, **req.model_dump())
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/plans/{plan_id}/blocks/{block_id}/execute")
async def api_execute_plan_block(plan_id: str, block_id: str, req: ExecuteBlockReq) -> dict[str, Any]:
    try:
        return await plan_weave.execute_plan_block(plan_id, block_id, permission_mode=req.permission_mode)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except plan_weave.PlanStateConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/plans/{plan_id}/blocks/{block_id}/review")
def api_review_plan_block(plan_id: str, block_id: str, req: ReviewBlockReq) -> dict[str, Any]:
    try:
        return plan_weave.review_plan_block(plan_id, block_id, passed=req.passed, notes=req.notes)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except plan_weave.PlanStateConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/plans/{plan_id}/export-board")
def api_export_plan_to_board(plan_id: str) -> dict[str, Any]:
    try:
        return plan_weave.export_plan_to_board(plan_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


# ---- Round 5D: Production Harness Infrastructure (MCP, Write-Only Secrets, Usage, Hooks) ----

class CreateMcpReq(BaseModel):
    name: str = Field(..., min_length=1, max_length=80)
    description: str = ""
    transport: str = "stdio"
    command: str = ""
    args: list[str] = Field(default_factory=list)
    url: str = ""
    headers: dict[str, str] = Field(default_factory=dict)
    env: dict[str, str] = Field(default_factory=dict)
    enabled: bool = True


class UpdateMcpReq(BaseModel):
    name: str | None = None
    description: str | None = None
    transport: str | None = None
    command: str | None = None
    args: list[str] | None = None
    url: str | None = None
    headers: dict[str, str] | None = None
    env: dict[str, str] | None = None
    enabled: bool | None = None


class CallMcpToolReq(BaseModel):
    tool_name: str = Field(..., min_length=1, max_length=120)
    arguments: dict[str, Any] = Field(default_factory=dict)


class SaveSecretReq(BaseModel):
    name: str = Field(..., min_length=2, max_length=64)
    value: str = Field(..., min_length=1, max_length=4000)
    note: str = ""
    inject_env: bool = True
    scope: str = "all"


class CreateHookReq(BaseModel):
    name: str = Field(..., min_length=1, max_length=100)
    event: str = "post_turn"
    command: str = Field(..., min_length=1, max_length=1200)
    matcher: str = ""
    timeout_sec: int = 20
    enabled: bool = True
    fail_open: bool = True


class UpdateHookReq(BaseModel):
    name: str | None = None
    event: str | None = None
    command: str | None = None
    matcher: str | None = None
    timeout_sec: int | None = None
    enabled: bool | None = None
    fail_open: bool | None = None


@app.get("/api/infra/mcp")
def api_list_mcp_servers() -> dict[str, Any]:
    return {"servers": storage.list_mcp_servers(), "presets": mcp_manager.MCP_PRESETS}


@app.post("/api/infra/mcp")
def api_create_mcp_server(req: CreateMcpReq) -> dict[str, Any]:
    srv = storage.create_mcp_server(**req.model_dump())
    return {"server": srv}


@app.patch("/api/infra/mcp/{server_id}")
def api_update_mcp_server(server_id: str, req: UpdateMcpReq) -> dict[str, Any]:
    srv = storage.update_mcp_server(server_id, **req.model_dump(exclude_none=True))
    if not srv:
        raise HTTPException(status_code=404, detail="找不到该 MCP 服务。")
    return {"server": srv}


@app.delete("/api/infra/mcp/{server_id}")
def api_delete_mcp_server(server_id: str) -> dict[str, Any]:
    return {"deleted": storage.delete_mcp_server(server_id)}


@app.post("/api/infra/mcp/{server_id}/discover")
async def api_discover_mcp_tools(server_id: str) -> dict[str, Any]:
    try:
        return await mcp_manager.probe_and_discover_tools(server_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except privacy.PrivacyBlockedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


@app.post("/api/infra/mcp/{server_id}/call")
async def api_call_mcp_tool(server_id: str, req: CallMcpToolReq) -> dict[str, Any]:
    try:
        out = await mcp_manager.call_mcp_tool(server_id, req.tool_name, req.arguments)
        return {"ok": True, "output": out}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except privacy.PrivacyBlockedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/infra/secrets")
def api_list_secrets() -> dict[str, Any]:
    return {"secrets": storage.list_secrets_meta()}


@app.post("/api/infra/secrets")
def api_save_secret(req: SaveSecretReq) -> dict[str, Any]:
    try:
        meta = infra.save_secret(**req.model_dump())
        return {"secret": meta}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/infra/secrets/{name}")
def api_delete_secret(name: str) -> dict[str, Any]:
    return {"deleted": storage.delete_secret_row(name.strip().upper())}


@app.get("/api/infra/usage")
def api_get_usage(days: int = 30) -> dict[str, Any]:
    return infra.get_usage_dashboard(days=days)


@app.delete("/api/infra/usage")
def api_clear_usage() -> dict[str, Any]:
    return {"deleted": storage.clear_usage_logs()}


@app.get("/api/infra/hooks")
def api_list_hooks() -> dict[str, Any]:
    return {"hooks": storage.list_lifecycle_hooks(), "events": infra.HOOK_EVENT_CATALOG}


@app.post("/api/infra/hooks")
def api_create_hook(req: CreateHookReq) -> dict[str, Any]:
    h = storage.create_lifecycle_hook(**req.model_dump())
    return {"hook": h}


@app.patch("/api/infra/hooks/{hook_id}")
def api_update_hook(hook_id: str, req: UpdateHookReq) -> dict[str, Any]:
    h = storage.update_lifecycle_hook(hook_id, **req.model_dump(exclude_none=True))
    if not h:
        raise HTTPException(status_code=404, detail="找不到该生命周期钩子。")
    return {"hook": h}


@app.delete("/api/infra/hooks/{hook_id}")
def api_delete_hook(hook_id: str) -> dict[str, Any]:
    return {"deleted": storage.delete_lifecycle_hook(hook_id)}


@app.post("/api/infra/hooks/{hook_id}/test")
async def api_test_hook(hook_id: str) -> dict[str, Any]:
    try:
        return await infra.test_lifecycle_hook(hook_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


class ResearchControl(BaseModel):
    run_id: str
    note: str = Field(default="", max_length=1500)


@app.post("/api/conversations/{conversation_id}/research/{action}")
async def research_control(conversation_id: str, action: str, request: ResearchControl) -> dict:
    state = event_bus.get_run(conversation_id)
    if action == "resume":
        try:
            resume_research(conversation_id, request.run_id, request.note)
        except ValueError as exc:
            raise HTTPException(409, str(exc)) from exc
    elif (action in {"pause", "continue"} and state and state.run_id == request.run_id
          and state.progress and state.progress.get("phase") not in {"deliver", "done"}):
        discovery.publish(state, save=True, pause_requested=action == "pause")
    else:
        raise HTTPException(409, "任务状态已变化，无法执行此操作。")
    return {"ok": True}


class Decision(BaseModel):
    part_id: str
    allow: bool


@app.post("/api/conversations/{conversation_id}/decision")
async def decide_command(conversation_id: str, decision: Decision) -> dict:
    state = event_bus.get_run(conversation_id)
    pending = state.approvals.get(decision.part_id) if state else None
    if pending is None or pending.done():
        raise HTTPException(409, "此请求已过期或已处理。")
    pending.set_result(decision.allow)
    return {"ok": True}


@app.get("/api/conversations/{conversation_id}/events")
async def api_conversation_events(conversation_id: str) -> StreamingResponse:
    if not storage.get_conversation(conversation_id):
        raise HTTPException(status_code=404, detail="未找到对应会话，请刷新列表后重试。")
    return StreamingResponse(
        event_bus.subscribe(conversation_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


# ---- Batch D: Literature Replication Traceability, Comparison & Offline Audit Pack ----

class RunReplicationReq(BaseModel):
    method: str = "example"
    offline_cache: bool = True
    sensitivity: bool = True
    cloud: bool = False
    ocr: str = "off"
    pause_after_plan: bool = False
    title: str = Field(default="", max_length=120)


class CompareReplicationsReq(BaseModel):
    run_id_a: str = Field(min_length=1, max_length=120)
    run_id_b: str = Field(min_length=1, max_length=120)


@app.get("/api/replication/cache-status")
def api_replication_cache_status() -> dict[str, Any]:
    return replication.cache_status()


@app.post("/api/replication/cache/import")
async def api_import_replication_cache(
    paper_pdf: UploadFile = File(...),
    penguins_csv: UploadFile = File(...),
) -> dict[str, Any]:
    pdf_bytes = await paper_pdf.read(32 * 1024 * 1024 + 1)
    csv_bytes = await penguins_csv.read(16 * 1024 * 1024 + 1)
    try:
        return replication.import_verified_sample_cache(pdf_bytes, csv_bytes)
    except FileExistsError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/projects/{project_id}/replications")
def api_list_project_replications(project_id: str, limit: int = Query(default=100, ge=1, le=200)) -> dict[str, Any]:
    if not storage.get_project(project_id):
        raise HTTPException(status_code=404, detail="找不到指定科研项目。")
    return {"runs": replication_audit.list_project_replications(project_id, limit=limit)}


@app.get("/api/projects/{project_id}/replications/{run_id}")
def api_get_project_replication(project_id: str, run_id: str) -> dict[str, Any]:
    if not storage.get_project(project_id):
        raise HTTPException(status_code=404, detail="找不到指定科研项目。")
    run = replication_audit.get_project_replication(project_id, run_id)
    if not run:
        raise HTTPException(status_code=404, detail="找不到该项目的复算记录。")
    return {"run": run}


@app.post("/api/projects/{project_id}/replications/run")
async def api_run_project_replication(project_id: str, req: RunReplicationReq) -> dict[str, Any]:
    if not storage.get_project(project_id):
        raise HTTPException(status_code=404, detail="找不到指定科研项目。")
    rep_payload: dict[str, Any] = {
        "method": req.method,
        "offline_cache": bool(req.offline_cache),
        "sensitivity": bool(req.sensitivity),
        "cloud": bool(req.cloud),
        "ocr": req.ocr,
    }
    try:
        replication.validate(rep_payload, [])
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    conv_title = req.title.strip() or (
        "离线复算 · Horst (2022) 企鹅数据" if req.offline_cache else f"文献复算 · {req.method}"
    )
    conv = storage.create_conversation(
        project_id=project_id,
        title=conv_title,
        workspace_mode="focused",
        workflow_mode="auto_pilot",
        execution_style="task",
        topology="single",
    )
    try:
        turn_res = await execute_conversation_turn(
            conversation_id=conv["id"],
            user_text=f"{conv_title}（独立复算与离线核查归档）",
            attachments=[],
            explicit_skills=[],
            mode_params={"replication": rep_payload, "pause_after_plan": bool(req.pause_after_plan)},
        )
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    active = event_bus.get_run(conv["id"])
    if active and active.task:
        await active.task

    source_run_id = str(turn_res.get("run_id") or "")
    saved = storage.find_replication_run_by_source(project_id, source_run_id)
    if not saved:
        runs = replication_audit.list_project_replications(project_id, limit=5)
        saved = next((r for r in runs if r.get("conversation_id") == conv["id"]), None)
    if not saved:
        raise HTTPException(status_code=500, detail="复算执行后未能记录可追溯结果。")
    decorated = replication_audit.get_project_replication(project_id, saved["id"]) or saved
    return {"run": decorated, "conversation_id": conv["id"]}


@app.post("/api/projects/{project_id}/replications/compare")
def api_compare_project_replications(project_id: str, req: CompareReplicationsReq) -> dict[str, Any]:
    if not storage.get_project(project_id):
        raise HTTPException(status_code=404, detail="找不到指定科研项目。")
    try:
        return replication_audit.compare_project_replications(project_id, req.run_id_a, req.run_id_b)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class LaunchReplicationResearchReq(BaseModel):
    question: str = Field(default="", max_length=1200)
    max_rounds: int = Field(default=2, ge=1, le=2)
    max_calls: int = Field(default=12, ge=6, le=14)
    parallelism: int = Field(default=2, ge=1, le=2)
    checklist: list[str] | None = None
    criteria: str = Field(default="", max_length=1200)
    pre_review_remediation: bool = True


@app.post("/api/projects/{project_id}/replications/{run_id}/research-loop")
async def api_launch_replication_research_loop(
    project_id: str,
    run_id: str,
    req: LaunchReplicationResearchReq,
) -> dict[str, Any]:
    if not storage.get_project(project_id):
        raise HTTPException(status_code=404, detail="找不到指定科研项目。")
    try:
        return await replication_research.launch_grounded_research_loop(
            project_id,
            run_id,
            question=req.question,
            max_rounds=req.max_rounds,
            max_calls=req.max_calls,
            parallelism=req.parallelism,
            checklist=req.checklist,
            criteria=req.criteria,
            pre_review_remediation=req.pre_review_remediation,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except replication_audit.AuditPackIntegrityError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/projects/{project_id}/replications/{run_id}/audit-pack")
def api_download_replication_audit_pack(project_id: str, run_id: str) -> Response:
    if not storage.get_project(project_id):
        raise HTTPException(status_code=404, detail="找不到指定科研项目。")
    try:
        filename, payload = replication_audit.build_offline_audit_pack(project_id, run_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except replication_audit.AuditPackIntegrityError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return Response(
        content=payload,
        media_type="application/zip",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


class CompareResearchRunsReq(BaseModel):
    conversation_id_a: str = Field(..., min_length=1, max_length=120)
    conversation_id_b: str = Field(..., min_length=1, max_length=120)


@app.get("/api/projects/{project_id}/research-runs")
def api_list_project_research_runs(
    project_id: str,
    source_replication_run_id: str = "",
    limit: int = 50,
) -> dict[str, Any]:
    if not storage.get_project(project_id):
        raise HTTPException(status_code=404, detail="找不到指定科研项目。")
    runs = research_diagnostics.list_project_research_runs(
        project_id,
        source_replication_run_id=source_replication_run_id.strip(),
        limit=max(1, min(100, limit)),
    )
    return {"project_id": project_id, "runs": runs}


@app.get("/api/projects/{project_id}/research-runs/{conversation_id}")
def api_get_project_research_run(
    project_id: str,
    conversation_id: str,
    run_id: str = "",
) -> dict[str, Any]:
    if not storage.get_project(project_id):
        raise HTTPException(status_code=404, detail="找不到指定科研项目。")
    try:
        run = research_diagnostics.get_research_run_detail(project_id, conversation_id, run_id=run_id.strip())
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"run": run}


@app.post("/api/projects/{project_id}/research-runs/compare")
def api_compare_project_research_runs(project_id: str, req: CompareResearchRunsReq) -> dict[str, Any]:
    if not storage.get_project(project_id):
        raise HTTPException(status_code=404, detail="找不到指定科研项目。")
    try:
        return research_diagnostics.compare_project_research_runs(
            project_id, req.conversation_id_a, req.conversation_id_b
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/projects/{project_id}/research-runs/{conversation_id}/evidence/{evidence_id}")
def api_inspect_research_evidence(
    project_id: str,
    conversation_id: str,
    evidence_id: str,
    run_id: str = "",
) -> dict[str, Any]:
    if not storage.get_project(project_id):
        raise HTTPException(status_code=404, detail="找不到指定科研项目。")
    try:
        detail = research_diagnostics.inspect_research_evidence(
            project_id, conversation_id, evidence_id, run_id=run_id.strip()
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except PermissionError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"evidence": detail}


@app.get("/api/projects/{project_id}/research-runs/{conversation_id}/verification-summary")
def api_export_research_verification_summary(
    project_id: str,
    conversation_id: str,
    run_id: str = "",
    format: str = "md",
) -> Response:
    if not storage.get_project(project_id):
        raise HTTPException(status_code=404, detail="找不到指定科研项目。")
    fmt = "json" if format.lower() == "json" else "md"
    try:
        filename, content_type, body = research_diagnostics.export_research_verification_summary(
            project_id, conversation_id, run_id=run_id.strip(), fmt=fmt
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return Response(
        content=body.encode("utf-8"),
        media_type=content_type,
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "no-store",
        },
    )


# ---- Workspace Files & Scientific Export / PPTX Preview ----

def _conv_cwd(conversation_id: str) -> Path:
    conv = storage.get_conversation(conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="未找到对应会话，请刷新列表后重试。")
    return Path(conv["cwd"])


@app.post("/api/conversations/{conversation_id}/files/ticket")
def api_issue_ticket(conversation_id: str) -> dict[str, Any]:
    return issue_file_ticket(conversation_id, _conv_cwd(conversation_id))


@app.get("/api/conversations/{conversation_id}/files")
def api_list_files(conversation_id: str, path: str = "") -> dict[str, Any]:
    try:
        cwd = _conv_cwd(conversation_id)
        return {"cwd": str(cwd), "items": list_workspace_tree(cwd, path)}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/conversations/{conversation_id}/files/read")
def api_read_file(conversation_id: str, path: str = Query(...)) -> dict[str, Any]:
    try:
        return read_workspace_file(_conv_cwd(conversation_id), path)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/conversations/{conversation_id}/files/raw")
def api_raw_file(conversation_id: str, path: str = Query(...), download: bool = False) -> FileResponse:
    try:
        target = resolve_safe_path(_conv_cwd(conversation_id), path)
        if not target.is_file():
            raise HTTPException(status_code=404, detail="未找到对应文件，请刷新文件列表后重试。")
        headers = {}
        if download:
            headers["Content-Disposition"] = f"attachment; filename*=UTF-8''{quote(target.name)}"
        return FileResponse(path=str(target), headers=headers)
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class WriteFileReq(BaseModel):
    path: str
    content: str


@app.put("/api/conversations/{conversation_id}/files/write")
def api_write_file(conversation_id: str, req: WriteFileReq) -> dict[str, Any]:
    try:
        return write_workspace_file(_conv_cwd(conversation_id), req.path, req.content)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/conversations/{conversation_id}/files/upload")
async def api_upload_file(
    conversation_id: str,
    file: UploadFile = File(...),
    subdir: str = Form(""),
) -> dict[str, Any]:
    try:
        cwd = _conv_cwd(conversation_id)
        fname = Path(file.filename or "upload.bin").name
        rel = f"{subdir.strip('/')}/{fname}" if subdir.strip("/") else fname
        target = resolve_safe_path(cwd, rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        data = await file.read()
        base = target
        index = 1
        while True:
            try:
                with target.open("xb") as out:
                    out.write(data)
                break
            except FileExistsError:
                index += 1
                target = base.with_name(f"{base.stem}-{index}{base.suffix}")
        return read_workspace_file(cwd, target.relative_to(cwd.resolve()).as_posix())
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/conversations/{conversation_id}/files")
def api_delete_file(conversation_id: str, path: str = Query(...)) -> dict[str, Any]:
    try:
        delete_workspace_path(_conv_cwd(conversation_id), path)
        return {"deleted": path}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/conversations/{conversation_id}/files/download-zip")
def api_download_zip(conversation_id: str, path: str = "") -> Response:
    try:
        data = create_workspace_zip(_conv_cwd(conversation_id), path)
        return Response(
            content=data,
            media_type="application/zip",
            headers={"Content-Disposition": "attachment; filename=workspace_artifacts.zip"},
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class ExportMarkdownReq(BaseModel):
    content: str
    format: str = "docx"
    title: str = "research_report"


@app.post("/api/export/markdown")
def api_export_markdown(req: ExportMarkdownReq) -> Response:
    try:
        data, mime, filename = export_markdown_bytes(req.content, req.format, req.title)
        return Response(
            content=data,
            media_type=mime,
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
        )
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/conversations/{conversation_id}/pptx/preview")
def api_pptx_preview(conversation_id: str, path: str = Query(...)) -> dict[str, Any]:
    try:
        target = resolve_safe_path(_conv_cwd(conversation_id), path)
        return render_pptx_preview(target)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/conversations/{conversation_id}/volume/data")
def api_volume_data(conversation_id: str, path: str = Query(...)) -> dict[str, Any]:
    try:
        target = resolve_safe_path(_conv_cwd(conversation_id), path)
        return parse_medical_volume(target)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/conversations/{conversation_id}/array/info")
def api_array_info(conversation_id: str, path: str = Query(...)) -> dict[str, Any]:
    try:
        target = resolve_safe_path(_conv_cwd(conversation_id), path)
        return inspect_numpy_array(target)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/conversations/{conversation_id}/samples/seed")
def api_seed_samples(conversation_id: str) -> dict[str, Any]:
    try:
        cwd = _conv_cwd(conversation_id)
        items = seed_scientific_samples(cwd)
        return {"created": items}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.websocket("/api/conversations/{conversation_id}/terminal/ws")
async def api_terminal_ws(websocket: WebSocket, conversation_id: str) -> None:
    if not _local_origin(websocket.headers.get("origin")):
        await websocket.close(code=1008)
        return
    conv = storage.get_conversation(conversation_id)
    if not conv:
        await websocket.close(code=4404, reason="Conversation not found")
        return
    await handle_terminal_ws(websocket, Path(conv["cwd"]))


class BuildPptxReq(BaseModel):
    output_path: str = "slides/presentation.pptx"
    spec: dict[str, Any]


@app.post("/api/conversations/{conversation_id}/pptx/build")
def api_pptx_build(conversation_id: str, req: BuildPptxReq) -> dict[str, Any]:
    try:
        cwd = _conv_cwd(conversation_id)
        out = resolve_safe_path(cwd, req.output_path)
        return build_presentation(req.spec, out, cwd)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/files/ticket-read")
def api_ticket_read(ticket: str = Query(...), path: str = Query(...)) -> FileResponse:
    try:
        root = verify_file_ticket(ticket)
        target = resolve_safe_path(root, path)
        if not target.is_file():
            raise HTTPException(status_code=404, detail="未找到对应文件，请刷新文件列表后重试。")
        return FileResponse(str(target))
    except HTTPException:
        raise
    except Exception as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc


# ---- Skills Lab ----

@app.get("/api/skills")
def api_list_skills(search: str = "") -> dict[str, Any]:
    skills = list_all_skills(search=search, include_body=False)
    cfg = load_config()
    return {
        "skills": skills,
        "count": len(skills),
        "mounted_dirs": cfg.extra_skill_dirs,
        "suggested_dirs": detect_suggested_skill_dirs(),
    }


@app.get("/api/skills/{slug}")
def api_get_skill(slug: str) -> dict[str, Any]:
    sk = get_skill_detail(slug)
    if not sk:
        raise HTTPException(status_code=404, detail="未找到对应技能，请刷新技能列表后重试。")
    return {"skill": sk}


class ToggleSkillReq(BaseModel):
    enabled: bool


@app.patch("/api/skills/{slug}")
def api_toggle_skill(slug: str, req: ToggleSkillReq) -> dict[str, Any]:
    return set_skill_enabled(slug, req.enabled)


class MountDirReq(BaseModel):
    path: str


@app.post("/api/skills/mount-dir")
def api_mount_skill_dir(req: MountDirReq) -> dict[str, Any]:
    try:
        return mount_skill_directory(req.path)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/skills/unmount-dir")
def api_unmount_skill_dir(req: MountDirReq) -> dict[str, Any]:
    return unmount_skill_directory(req.path)


class GithubPullReq(BaseModel):
    url: str


@app.post("/api/skills/import/github/preview")
async def api_github_preview(req: GithubPullReq) -> dict[str, Any]:
    try:
        return await pull_github_preview(req.url)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/skills/import/zip/preview")
async def api_zip_preview(file: UploadFile = File(...)) -> dict[str, Any]:
    try:
        raw = await file.read()
        summary = inspect_skill_zip(raw)
        pid = store_preview(file.filename or "upload.zip", raw)
        return {"preview_id": pid, "source": file.filename or "upload.zip", **summary}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class InstallPreviewReq(BaseModel):
    preview_id: str
    slugs: list[str] | None = None


@app.post("/api/skills/import/install")
def api_install_preview(req: InstallPreviewReq) -> dict[str, Any]:
    try:
        return install_from_preview(req.preview_id, req.slugs)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---- Image Studio & SVG Vectorizer ----

@app.get("/api/images")
def api_list_images() -> dict[str, Any]:
    return {"jobs": storage.list_image_jobs(), "templates": IMAGE_TEMPLATES}


@app.post("/api/images/generate")
async def api_generate_image(
    prompt: str = Form(""),
    size: str = Form("1024x1024"),
    count: int = Form(1),
    model: str = Form(""),
    reference: UploadFile | None = File(None),
) -> dict[str, Any]:
    try:
        ref_bytes = await reference.read() if reference else None
        ref_name = reference.filename if reference else None
        job = await submit_image_job(
            prompt=prompt,
            size=size,
            count=count,
            model=model or None,
            reference_bytes=ref_bytes,
            reference_name=ref_name,
        )
        return {"job": job}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/images/vectorize")
async def api_vectorize_upload(
    file: UploadFile = File(...),
    colors: int = Form(10),
    prompt: str = Form("矢量图转换"),
) -> dict[str, Any]:
    try:
        raw = await file.read()
        job = vectorize_gallery_image(raw, prompt=prompt or (file.filename or "SVG"), max_colors=colors)
        return {"job": job}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


class UpdateSvgReq(BaseModel):
    svg: str


@app.put("/api/images/{job_id}/svg")
def api_update_svg(job_id: str, req: UpdateSvgReq) -> dict[str, Any]:
    try:
        return {"job": update_gallery_svg(job_id, req.svg)}
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/images/asset/{filename}")
def api_image_asset(filename: str) -> FileResponse:
    safe_name = Path(filename).name
    target = (IMAGE_HISTORY_DIR / safe_name).resolve()
    if not target.is_file() or target.parent != IMAGE_HISTORY_DIR.resolve():
        raise HTTPException(status_code=404, detail="未找到对应图件资源，请刷新列表后重试。")
    return FileResponse(str(target))


@app.delete("/api/images/{job_id}")
def api_delete_image(job_id: str) -> dict[str, Any]:
    job = storage.get_image_job(job_id)
    if job:
        for fn in job.get("result_files") or []:
            p = IMAGE_HISTORY_DIR / Path(fn).name
            if p.is_file():
                p.unlink(missing_ok=True)
    return {"deleted": storage.delete_image_job(job_id)}


# ---- Paper Preparation Studio ----

@app.get("/api/paper/venues")
def api_list_venues(discipline: str = "All disciplines", query: str = "") -> dict[str, Any]:
    return {"disciplines": DISCIPLINES, "venues": list_venues(discipline=discipline, query=query)}


class CustomVenueReq(BaseModel):
    name: str
    short_name: str
    discipline: str = "Computer Science"
    deadline_iso: str = ""
    deadline_label: str = "TBA"
    template_format: str = "latex"
    url: str = ""
    notes: str = ""


@app.post("/api/paper/venues")
def api_add_venue(req: CustomVenueReq) -> dict[str, Any]:
    v = storage.add_custom_venue(**req.model_dump())
    return {"venue": v}


# ---- Paper Studio 2.0: Persistent Manuscripts, Figure Manager, Vision FDV, Audit & BibTeX ----

def _enrich_paper(paper: dict[str, Any]) -> dict[str, Any]:
    two_col = bool(paper.get("two_column"))
    figs = paper.get("figures")
    if isinstance(figs, list):
        enriched = []
        for f in figs:
            fc = dict(f)
            fc["latex_snippet"] = paper_studio.build_figure_latex(fc, two_column=two_col)
            enriched.append(fc)
        paper = {**paper, "figures": enriched}
    return paper


class CreatePaperReq(BaseModel):
    project_id: str = "default"
    title: str = "Untitled Scientific Manuscript"
    venue_id: str = "acl-2027-arr"
    authors: str = "Anonymous Submission"
    abstract_notes: str = ""
    action: str = "draft"
    two_column: bool | None = None
    references_bib: str = ""


class UpdatePaperReq(BaseModel):
    title: str | None = None
    venue_id: str | None = None
    authors: str | None = None
    abstract_notes: str | None = None
    action: str | None = None
    two_column: bool | None = None
    manuscript_tex: str | None = None
    references_bib: str | None = None
    linked_conversation_id: str | None = None


class UpdateFigureReq(BaseModel):
    label: str | None = None
    title: str | None = None
    layout_span: str | None = None
    width_spec: str | None = None
    subfigures: list[dict[str, Any]] | None = None
    caption: str | None = None
    key_findings: list[str] | None = None


class ReorderFiguresReq(BaseModel):
    ordered_ids: list[str]


class AnalyzeFigureReq(BaseModel):
    model_profile_id: str = ""
    custom_prompt: str = ""
    apply_suggestions: bool = True


class DraftPaperReq(BaseModel):
    mode: str = "results_discussion"
    instructions: str = ""
    model_profile_id: str = ""


class ReviewPaperReq(BaseModel):
    reviewer_model_id: str = ""


class VerifyBibReq(BaseModel):
    references_bib: str | None = None


class SearchBibReq(BaseModel):
    query: str
    limit: int = 6


@app.get("/api/papers")
def api_list_papers(project_id: str | None = None) -> dict[str, Any]:
    return {"papers": storage.list_paper_projects(project_id=project_id)}


@app.post("/api/papers")
def api_create_paper(req: CreatePaperReq) -> dict[str, Any]:
    venue = paper_studio.get_venue(req.venue_id) or paper_studio.BUILTIN_VENUES[0]
    two_col = paper_studio.is_venue_two_column(venue) if req.two_column is None else bool(req.two_column)
    tex = paper_studio.build_latex_skeleton(
        venue,
        req.title,
        authors=req.authors,
        abstract_notes=req.abstract_notes,
        two_column=two_col,
    )
    paper = storage.create_paper_project(
        project_id=req.project_id,
        title=req.title,
        venue_id=venue["id"],
        authors=req.authors,
        abstract_notes=req.abstract_notes,
        action=req.action,
        two_column=two_col,
        manuscript_tex=tex,
        references_bib=req.references_bib,
    )
    full = storage.get_paper_project(paper["id"]) or paper
    paper_studio.sync_paper_workspace_files(full)
    return {"paper": _enrich_paper(full)}


@app.get("/api/papers/{paper_id}")
def api_get_paper(paper_id: str) -> dict[str, Any]:
    paper = storage.get_paper_project(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="找不到该论文项目。")
    return {"paper": _enrich_paper(paper)}


@app.patch("/api/papers/{paper_id}")
def api_update_paper(paper_id: str, req: UpdatePaperReq) -> dict[str, Any]:
    existing = storage.get_paper_project(paper_id)
    if not existing:
        raise HTTPException(status_code=404, detail="找不到该论文项目。")
    payload = {k: v for k, v in req.model_dump().items() if v is not None}
    if "venue_id" in payload and "two_column" not in payload:
        v = paper_studio.get_venue(str(payload["venue_id"]))
        if v:
            payload["two_column"] = paper_studio.is_venue_two_column(v)
    if "manuscript_tex" not in payload and any(k in payload for k in ("title", "authors", "two_column")):
        payload["manuscript_tex"] = paper_studio.sync_tex_metadata(
            str(existing.get("manuscript_tex") or ""),
            title=str(payload["title"]) if "title" in payload else None,
            authors=str(payload["authors"]) if "authors" in payload else None,
            two_column=bool(payload["two_column"]) if "two_column" in payload else None,
        )
    updated = storage.update_paper_project(paper_id, **payload)
    assert updated is not None
    paper_studio.sync_paper_workspace_files(updated)
    return {"paper": _enrich_paper(updated)}


@app.delete("/api/papers/{paper_id}")
def api_delete_paper(paper_id: str) -> dict[str, Any]:
    existing = storage.get_paper_project(paper_id)
    deleted = storage.delete_paper_project(paper_id)
    if deleted and existing:
        paper_studio.cleanup_paper_directory(str(existing.get("cwd") or ""))
    return {"deleted": deleted}


@app.post("/api/papers/{paper_id}/figures")
async def api_upload_paper_figure(
    paper_id: str,
    file: UploadFile = File(...),
    title: str = Form(""),
    caption: str = Form(""),
    layout_span: str = Form("single"),
) -> dict[str, Any]:
    paper = storage.get_paper_project(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="找不到该论文项目。")
    fname = Path(file.filename or "figure.png").name
    ext = Path(fname).suffix.lower()
    if ext not in paper_studio.ALLOWED_FIGURE_EXTS:
        raise HTTPException(
            status_code=400,
            detail=f"不支持的图件格式 `{ext}`，请上传 PNG / JPG / WEBP / SVG / PDF / TIFF。",
        )
    cwd = Path(paper["cwd"])
    fig_dir = cwd / "figures"
    fig_dir.mkdir(parents=True, exist_ok=True)
    safe_stem = re.sub(r"[^A-Za-z0-9_\-.]+", "_", Path(fname).stem).strip("_") or "figure"
    target = fig_dir / f"{safe_stem}{ext}"
    idx = 2
    while target.exists():
        target = fig_dir / f"{safe_stem}_{idx}{ext}"
        idx += 1
    data = await file.read()
    target.write_bytes(data)
    rel_path = target.relative_to(cwd.resolve()).as_posix()

    try:
        meta = paper_studio.inspect_figure_file(cwd, rel_path)
    except Exception as exc:
        target.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail=f"图件解析失败：{exc}") from exc

    existing_labels = {str(f["label"]) for f in paper.get("figures") or []}
    label = paper_studio.slugify_figure_label(fname, existing_labels)
    clean_title = title.strip() or Path(fname).stem.replace("_", " ").replace("-", " ").strip()
    span = "double" if (layout_span == "double" or (meta["width_px"] >= 1600 and meta["height_px"] > 0 and meta["width_px"] / meta["height_px"] >= 1.7)) else "single"
    width_spec = r"0.92\textwidth" if (paper.get("two_column") and span == "double") else r"0.96\linewidth"

    fig = storage.create_paper_figure(
        paper_id=paper_id,
        label=label,
        title=clean_title,
        file_path=rel_path,
        preview_path=meta["preview_path"],
        file_kind=meta["file_kind"],
        width_px=meta["width_px"],
        height_px=meta["height_px"],
        dpi=meta["dpi"],
        layout_span=span,
        width_spec=width_spec,
        caption=caption.strip(),
        key_findings=[],
    )
    updated_paper = storage.get_paper_project(paper_id)
    assert updated_paper is not None
    paper_studio.sync_paper_workspace_files(updated_paper)
    enriched_fig = {**fig, "latex_snippet": paper_studio.build_figure_latex(fig, two_column=bool(updated_paper["two_column"]))}
    return {"figure": enriched_fig, "paper": _enrich_paper(updated_paper)}


@app.get("/api/papers/{paper_id}/figures/{figure_id}/asset")
def api_paper_figure_asset(paper_id: str, figure_id: str, preview: bool = True) -> FileResponse:
    paper = storage.get_paper_project(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="找不到该论文项目。")
    fig = storage.get_paper_figure(figure_id)
    if not fig or fig["paper_id"] != paper_id:
        raise HTTPException(status_code=404, detail="找不到该图件。")
    rel = fig["preview_path"] if (preview and fig.get("preview_path")) else fig["file_path"]
    target = resolve_safe_path(paper["cwd"], rel)
    if not target.is_file():
        raise HTTPException(status_code=404, detail="图件文件不存在。")
    headers = {"X-Content-Type-Options": "nosniff"}
    if target.suffix.lower() == ".svg":
        headers["Content-Security-Policy"] = "sandbox"
    return FileResponse(str(target), headers=headers)


@app.patch("/api/papers/{paper_id}/figures/{figure_id}")
def api_update_paper_figure(paper_id: str, figure_id: str, req: UpdateFigureReq) -> dict[str, Any]:
    fig = storage.get_paper_figure(figure_id)
    if not fig or fig["paper_id"] != paper_id:
        raise HTTPException(status_code=404, detail="找不到该图件。")
    paper_before = storage.get_paper_project(paper_id)
    if not paper_before:
        raise HTTPException(status_code=404, detail="找不到该论文项目。")
    payload = {k: v for k, v in req.model_dump().items() if v is not None}
    old_label = str(fig["label"])
    new_label = old_label
    if "label" in payload:
        raw_lbl = str(payload["label"]).strip()
        if not raw_lbl:
            raise HTTPException(status_code=400, detail="图件 LaTeX 标签不能为空。")
        if not raw_lbl.startswith("fig:"):
            raw_lbl = "fig:" + re.sub(r"[^a-zA-Z0-9_:\-]+", "_", raw_lbl)
        if any(f["id"] != figure_id and f["label"] == raw_lbl for f in (paper_before.get("figures") or [])):
            raise HTTPException(status_code=400, detail=f"图件标签 `{raw_lbl}` 已被其他图件占用，请更换唯一标识。")
        payload["label"] = raw_lbl
        new_label = raw_lbl
    updated_fig = storage.update_paper_figure(figure_id, **payload)
    if new_label != old_label:
        renamed_tex = paper_studio.rename_figure_label_in_tex(str(paper_before.get("manuscript_tex") or ""), old_label, new_label)
        storage.update_paper_project(paper_id, manuscript_tex=renamed_tex)
    paper = storage.get_paper_project(paper_id)
    assert updated_fig is not None and paper is not None
    paper_studio.sync_paper_workspace_files(paper)
    return {
        "figure": {**updated_fig, "latex_snippet": paper_studio.build_figure_latex(updated_fig, two_column=bool(paper["two_column"]))},
        "paper": _enrich_paper(paper),
    }


@app.delete("/api/papers/{paper_id}/figures/{figure_id}")
def api_delete_paper_figure(paper_id: str, figure_id: str) -> dict[str, Any]:
    fig = storage.get_paper_figure(figure_id)
    if not fig or fig["paper_id"] != paper_id:
        raise HTTPException(status_code=404, detail="找不到该图件。")
    ok = storage.delete_paper_figure(figure_id)
    paper = storage.get_paper_project(paper_id)
    if ok and paper:
        keep: set[str] = set()
        for other in paper.get("figures") or []:
            for k in ("file_path", "preview_path", "data_file_path"):
                if other.get(k):
                    keep.add(str(other[k]))
        paper_studio.cleanup_figure_files(
            str(paper.get("cwd") or ""),
            [str(fig.get("file_path") or ""), str(fig.get("preview_path") or ""), str(fig.get("data_file_path") or "")],
            keep,
        )
        paper_studio.sync_paper_workspace_files(paper)
    return {"deleted": ok, "paper": _enrich_paper(paper) if paper else None}


@app.post("/api/papers/{paper_id}/figures/reorder")
def api_reorder_paper_figures(paper_id: str, req: ReorderFiguresReq) -> dict[str, Any]:
    paper = storage.get_paper_project(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="找不到该论文项目。")
    storage.reorder_paper_figures(paper_id, req.ordered_ids)
    updated = storage.get_paper_project(paper_id)
    assert updated is not None
    paper_studio.sync_paper_workspace_files(updated)
    return {"paper": _enrich_paper(updated)}


@app.post("/api/papers/{paper_id}/figures/{figure_id}/data")
async def api_attach_figure_data(paper_id: str, figure_id: str, file: UploadFile = File(...)) -> dict[str, Any]:
    paper = storage.get_paper_project(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="找不到该论文项目。")
    fig = storage.get_paper_figure(figure_id)
    if not fig or fig["paper_id"] != paper_id:
        raise HTTPException(status_code=404, detail="找不到该图件。")
    fname = Path(file.filename or "data.csv").name
    ext = Path(fname).suffix.lower()
    if ext not in paper_studio.ALLOWED_DATA_EXTS:
        raise HTTPException(status_code=400, detail="请上传 CSV 或 TSV 原始实验数据表。")
    cwd = Path(paper["cwd"])
    data_dir = cwd / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    safe_stem = re.sub(r"[^A-Za-z0-9_\-.]+", "_", Path(fname).stem).strip("_") or "table"
    target = data_dir / f"{safe_stem}{ext}"
    idx = 2
    while target.exists():
        target = data_dir / f"{safe_stem}_{idx}{ext}"
        idx += 1
    old_data = str(fig.get("data_file_path") or "")
    target.write_bytes(await file.read())
    summary = paper_studio.extract_csv_ground_truth(target)
    rel_data = target.relative_to(cwd.resolve()).as_posix()
    updated_fig = storage.update_paper_figure(
        figure_id,
        data_file_path=rel_data,
        data_summary=summary,
    )
    updated_paper = storage.get_paper_project(paper_id)
    assert updated_fig is not None and updated_paper is not None
    if old_data and old_data != rel_data:
        keep = {str(o.get("data_file_path") or "") for o in (updated_paper.get("figures") or [])}
        paper_studio.cleanup_figure_files(str(cwd), [old_data], keep)
    paper_studio.sync_paper_workspace_files(updated_paper)
    try:
        project_hub.metabolize_paper_project(updated_paper)
    except Exception:
        pass
    return {
        "figure": {**updated_fig, "latex_snippet": paper_studio.build_figure_latex(updated_fig, two_column=bool(updated_paper["two_column"]))},
        "paper": _enrich_paper(updated_paper),
    }


@app.post("/api/papers/{paper_id}/figures/{figure_id}/analyze")
async def api_analyze_paper_figure(paper_id: str, figure_id: str, req: AnalyzeFigureReq) -> dict[str, Any]:
    paper = storage.get_paper_project(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="找不到该论文项目。")
    fig = storage.get_paper_figure(figure_id)
    if not fig or fig["paper_id"] != paper_id:
        raise HTTPException(status_code=404, detail="找不到该图件。")
    try:
        analysis = await paper_studio.analyze_figure_with_vision(
            paper,
            fig,
            model_profile_id=req.model_profile_id,
            custom_prompt=req.custom_prompt,
        )
    except privacy.PrivacyBlockedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    updates: dict[str, Any] = {"vision_analysis": analysis}
    if req.apply_suggestions:
        if analysis.get("suggested_caption") and not (fig.get("caption") or "").strip():
            updates["caption"] = analysis["suggested_caption"]
        if analysis.get("panels") and not (fig.get("subfigures") or []):
            updates["subfigures"] = analysis["panels"]
        if analysis.get("quantitative_findings") and not (fig.get("key_findings") or []):
            updates["key_findings"] = analysis["quantitative_findings"]
    updated_fig = storage.update_paper_figure(figure_id, **updates)
    updated_paper = storage.get_paper_project(paper_id)
    assert updated_fig is not None and updated_paper is not None
    paper_studio.sync_paper_workspace_files(updated_paper)
    try:
        project_hub.metabolize_paper_project(updated_paper)
    except Exception:
        pass
    return {
        "analysis": analysis,
        "figure": {**updated_fig, "latex_snippet": paper_studio.build_figure_latex(updated_fig, two_column=bool(updated_paper["two_column"]))},
        "paper": _enrich_paper(updated_paper),
    }


@app.post("/api/papers/{paper_id}/draft")
async def api_draft_paper(paper_id: str, req: DraftPaperReq) -> dict[str, Any]:
    paper = storage.get_paper_project(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="找不到该论文项目。")
    venue = paper_studio.get_venue(paper.get("venue_id", ""))
    try:
        res = await paper_studio.draft_paper_section(
            paper,
            paper.get("figures") or [],
            venue,
            mode=req.mode,
            instructions=req.instructions,
            model_profile_id=req.model_profile_id,
        )
    except privacy.PrivacyBlockedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc

    updated = storage.update_paper_project(paper_id, manuscript_tex=res["manuscript_tex"])
    assert updated is not None
    paper_studio.sync_paper_workspace_files(updated)
    return {**res, "paper": _enrich_paper(updated)}


@app.post("/api/papers/{paper_id}/review")
async def api_review_paper(paper_id: str, req: ReviewPaperReq) -> dict[str, Any]:
    paper = storage.get_paper_project(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="找不到该论文项目。")
    venue = paper_studio.get_venue(paper.get("venue_id", ""))
    try:
        report = await paper_audit.run_independent_paper_review(
            paper,
            paper.get("figures") or [],
            venue,
            reviewer_model_id=req.reviewer_model_id,
        )
    except privacy.PrivacyBlockedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    updated = storage.update_paper_project(paper_id, review_report=report)
    assert updated is not None
    try:
        project_hub.metabolize_paper_project(updated)
    except Exception:
        pass
    return {"report": report, "paper": _enrich_paper(updated)}


@app.post("/api/papers/{paper_id}/verify-bib")
async def api_verify_paper_bib(paper_id: str, req: VerifyBibReq) -> dict[str, Any]:
    paper = storage.get_paper_project(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="找不到该论文项目。")
    bib_text = req.references_bib if req.references_bib is not None else str(paper.get("references_bib") or "")
    report = await paper_audit.verify_bibtex_entries(bib_text, str(paper.get("manuscript_tex") or ""))
    updates: dict[str, Any] = {"bib_report": report}
    if req.references_bib is not None:
        updates["references_bib"] = req.references_bib
    updated = storage.update_paper_project(paper_id, **updates)
    assert updated is not None
    paper_studio.sync_paper_workspace_files(updated)
    try:
        project_hub.metabolize_paper_project(updated)
    except Exception:
        pass
    return {"report": report, "paper": _enrich_paper(updated)}


@app.post("/api/papers/{paper_id}/bib/search")
async def api_search_paper_bib(paper_id: str, req: SearchBibReq) -> dict[str, Any]:
    paper = storage.get_paper_project(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="找不到该论文项目。")
    q = req.query.strip()
    if not q:
        raise HTTPException(status_code=400, detail="请输入文献检索关键词或 DOI。")
    cfg = load_config()
    if cfg.privacy.mode == "local_only":
        raise HTTPException(
            status_code=403,
            detail="纯本地隐私模式已拦截在线文献检索；可使用「从项目文献库导入」加载本地题录。",
        )
    executor = ToolExecutor(
        paper.get("cwd") or cfg.default_workspace,
        project_id=str(paper.get("project_id") or "default"),
    )
    try:
        data = await literature.search(
            executor,
            {
                "query": q,
                "sources": ["OpenAlex", "Crossref", "arXiv"],
                "limit": max(1, min(12, req.limit)),
            },
        )
        items = []
        used_keys: set[str] = set()
        for p in data.get("papers") or []:
            first_au = str((p.get("authors") or ["author"])[0] or "author").strip()
            au_parts = first_au.split()
            first_last = re.sub(r"[^a-z0-9]", "", (au_parts[-1] if au_parts else "author").lower()) or "ref"
            yr = str(p.get("year") or "2025")
            title_parts = str(p.get("title") or "study").split()
            word = re.sub(r"[^a-z0-9]", "", (title_parts[0] if title_parts else "study").lower()) or "work"
            base_key = f"{first_last}{yr}{word}"
            key = base_key
            idx = 2
            while key in used_keys:
                key = f"{base_key}_{idx}"
                idx += 1
            used_keys.add(key)
            bib = paper_audit._format_fixed_bibtex(key, "article", p)
            items.append({**p, "cite_key": key, "bibtex": bib})
        return {"papers": items, "counts": data.get("counts") or {}, "warnings": data.get("warnings") or []}
    except privacy.PrivacyBlockedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/papers/{paper_id}/bib/import-library")
def api_import_paper_bib_from_library(
    paper_id: str,
    req: dict[str, Any] = Body(default_factory=dict),
) -> dict[str, Any]:
    paper = storage.get_paper_project(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="找不到该论文项目。")
    raw_ids = (req or {}).get("paper_ids")
    paper_ids = [str(item).strip() for item in raw_ids if str(item).strip()] if isinstance(raw_ids, list) else None
    try:
        return paper_studio.import_library_bibtex(paper, paper_ids=paper_ids)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/papers/{paper_id}/compile")
def api_compile_paper(paper_id: str) -> dict[str, Any]:
    paper = storage.get_paper_project(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="找不到该论文项目。")
    return paper_studio.compile_paper_latex(paper)


@app.get("/api/papers/{paper_id}/export-zip")
def api_export_paper_zip(paper_id: str) -> Response:
    paper = storage.get_paper_project(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="找不到该论文项目。")
    data = paper_studio.build_submission_zip(paper)
    slug = re.sub(r"[^A-Za-z0-9_\-]+", "_", paper["title"])[:40].strip("_") or "probelab_manuscript"
    return Response(
        content=data,
        media_type="application/zip",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(slug + '_submission.zip')}"},
    )


@app.post("/api/papers/{paper_id}/export-docx")
def api_export_paper_docx(paper_id: str) -> Response:
    paper = storage.get_paper_project(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="找不到该论文项目。")
    try:
        data = paper_studio.export_paper_docx(paper)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    slug = re.sub(r"[^A-Za-z0-9_\-]+", "_", paper["title"])[:40].strip("_") or "probelab_manuscript"
    return Response(
        content=data,
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(slug + '.docx')}"},
    )


@app.post("/api/papers/{paper_id}/handoff-conversation")
def api_handoff_paper_conversation(paper_id: str) -> dict[str, Any]:
    """Create or reuse a linked paper conversation and sync main.tex, references.bib, figures/*, data/* into its sandbox."""
    paper = storage.get_paper_project(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="找不到该论文项目。")
    venue = paper_studio.get_venue(paper.get("venue_id", "")) or paper_studio.BUILTIN_VENUES[0]
    conv = (
        storage.get_conversation(str(paper.get("linked_conversation_id") or ""))
        if paper.get("linked_conversation_id")
        else None
    )
    if not conv:
        conv = storage.create_conversation(
            project_id=paper.get("project_id") or "default",
            title=f"{venue['short_name']} · {paper['title'][:36]}",
            workspace_mode="paper",
            workflow_mode="paper_writing",
            topology="novix_5_agent",
            metadata={"paper_id": paper_id, "venue_id": venue["id"], "paper_action": paper.get("action", "draft")},
        )
        storage.update_paper_project(paper_id, linked_conversation_id=conv["id"])
    copied = paper_studio.sync_paper_to_conversation(paper, Path(conv["cwd"]))
    updated_paper = storage.get_paper_project(paper_id) or paper
    return {"conversation": conv, "paper": _enrich_paper(updated_paper), "copied_files": copied}


# ---- Round 4: Scientify x Novix Project Pipeline & Continuous Knowledge Metabolism ----

class UpdatePipelineReq(BaseModel):
    goal: str | None = None
    target_venue_id: str | None = None
    auto_inject_knowledge: bool | None = None
    stage_overrides: dict[str, Any] | None = None
    checklist: list[dict[str, Any]] | None = None


class CreateKnowledgeCardReq(BaseModel):
    card_type: str = "verified_finding"
    title: str = Field(..., min_length=1, max_length=220)
    summary: str = ""
    evidence: str = ""
    avoid_rule: str = ""
    doi_or_ref: str = ""
    confidence: float = 0.85
    pinned: bool = False
    tags: list[str] = Field(default_factory=list)
    metrics: list[float] = Field(default_factory=list)


class UpdateKnowledgeCardReq(BaseModel):
    card_type: str | None = None
    title: str | None = None
    summary: str | None = None
    evidence: str | None = None
    avoid_rule: str | None = None
    doi_or_ref: str | None = None
    confidence: float | None = None
    status: str | None = None
    pinned: bool | None = None
    tags: list[str] | None = None
    expected_revision: int | None = None


class ReviewKnowledgeCardReq(BaseModel):
    decision: str
    reason: str = ""
    evidence_note: str = ""
    expected_revision: int | None = None
    expected_status: str | None = None


class DistillKnowledgeReq(BaseModel):
    model_profile_id: str = ""


@app.get("/api/projects/{project_id}/pipeline")
def api_get_project_pipeline(project_id: str) -> dict[str, Any]:
    try:
        return {"pipeline": project_hub.compute_project_pipeline(project_id, strict=True)}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.patch("/api/projects/{project_id}/pipeline")
def api_update_project_pipeline(project_id: str, req: UpdatePipelineReq) -> dict[str, Any]:
    try:
        pid = project_hub.resolve_project_id(project_id, strict=True)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    payload = {k: v for k, v in req.model_dump().items() if v is not None}
    storage.update_project_pipeline_record(pid, **payload)
    project_hub.sync_project_knowledge_ledger(pid)
    return {"pipeline": project_hub.compute_project_pipeline(pid, strict=True)}


@app.get("/api/projects/{project_id}/knowledge")
def api_list_project_knowledge(
    project_id: str,
    card_type: str = "all",
    status: str = "active",
    query: str = "",
) -> dict[str, Any]:
    try:
        cards = project_hub.list_knowledge_cards_enriched(
            project_id, card_type=card_type, status=status, query=query, strict=True
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return {"cards": cards, "count": len(cards)}


@app.get("/api/projects/{project_id}/knowledge/context")
def api_preview_knowledge_context(project_id: str, target: str = "chat", max_chars: int = 2400) -> dict[str, Any]:
    """Transparent live preview of the exact Knowledge Metabolism context block injected into prompts."""
    try:
        pid = project_hub.resolve_project_id(project_id, strict=True)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    safe_target = target if target in {"chat", "brainstorm", "paper"} else "chat"
    safe_chars = max(400, min(6000, int(max_chars)))
    rec = storage.get_project_pipeline_record(pid)
    ctx = project_hub.build_knowledge_context(pid, target=safe_target, max_chars=safe_chars)
    cand_count = len(storage.list_knowledge_cards(pid, status="candidate", limit=300))
    rej_count = len(storage.list_knowledge_cards(pid, status="rejected", limit=300))
    return {
        "project_id": pid,
        "target": safe_target,
        "auto_inject_knowledge": bool(rec.get("auto_inject_knowledge", True)),
        "max_chars": safe_chars,
        "char_count": len(ctx),
        "candidate_count": cand_count,
        "rejected_count": rej_count,
        "context": ctx,
    }


@app.post("/api/projects/{project_id}/knowledge")
def api_create_project_knowledge(project_id: str, req: CreateKnowledgeCardReq) -> dict[str, Any]:
    try:
        return project_hub.create_manual_knowledge_card(
            project_id,
            card_type=req.card_type,
            title=req.title,
            summary=req.summary,
            evidence=req.evidence,
            avoid_rule=req.avoid_rule,
            doi_or_ref=req.doi_or_ref,
            confidence=req.confidence,
            pinned=req.pinned,
            tags=req.tags,
            metrics=req.metrics,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.patch("/api/projects/{project_id}/knowledge/{card_id}")
def api_update_project_knowledge(project_id: str, card_id: str, req: UpdateKnowledgeCardReq) -> dict[str, Any]:
    payload = {k: v for k, v in req.model_dump().items() if v is not None}
    try:
        return project_hub.update_knowledge_card_guarded(project_id, card_id, payload)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except project_hub.KnowledgeStateConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/projects/{project_id}/knowledge/{card_id}/review")
def api_review_project_knowledge(project_id: str, card_id: str, req: ReviewKnowledgeCardReq) -> dict[str, Any]:
    try:
        return project_hub.review_knowledge_card(
            project_id,
            card_id,
            decision=req.decision,
            reason=req.reason,
            evidence_note=req.evidence_note,
            expected_revision=req.expected_revision,
            expected_status=req.expected_status,
        )
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except project_hub.KnowledgeStateConflictError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.delete("/api/projects/{project_id}/knowledge/{card_id}")
def api_delete_project_knowledge(project_id: str, card_id: str) -> dict[str, Any]:
    try:
        pid = project_hub.resolve_project_id(project_id, strict=True)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    existing = storage.get_knowledge_card(card_id)
    if not existing or existing["project_id"] != pid:
        raise HTTPException(status_code=404, detail="找不到该知识卡片。")
    deleted = storage.delete_knowledge_card(card_id)
    project_hub.sync_project_knowledge_ledger(pid)
    return {"deleted": deleted, "pipeline": project_hub.compute_project_pipeline(pid)}


@app.post("/api/projects/{project_id}/knowledge/metabolize")
def api_metabolize_project(project_id: str) -> dict[str, Any]:
    try:
        stats = project_hub.metabolize_project_artifacts(project_id, strict=True)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"stats": stats, "pipeline": project_hub.compute_project_pipeline(stats["project_id"])}


@app.post("/api/projects/{project_id}/knowledge/distill")
async def api_distill_project_knowledge(project_id: str, req: DistillKnowledgeReq) -> dict[str, Any]:
    try:
        stats = await project_hub.distill_project_knowledge(project_id, model_profile_id=req.model_profile_id, strict=True)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except privacy.PrivacyBlockedError as exc:
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    return {"stats": stats, "pipeline": project_hub.compute_project_pipeline(stats["project_id"])}


@app.get("/api/projects/{project_id}/knowledge/ledger")
def api_export_knowledge_ledger(project_id: str) -> Response:
    try:
        pid = project_hub.resolve_project_id(project_id, strict=True)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    md = project_hub.render_knowledge_ledger_md(pid)
    return Response(
        content=md.encode("utf-8"),
        media_type="text/markdown; charset=utf-8",
        headers={"Content-Disposition": f'attachment; filename="knowledge_metabolism_{pid}.md"'},
    )


# ---- Scientific Brainstorm Studio (TapNow x AI Co-Scientist) ----

@app.get("/api/brainstorm")
def api_list_brainstorm(project_id: str | None = None) -> dict[str, Any]:
    return {"sessions": brainstorm.list_sessions(project_id=project_id)}


@app.post("/api/brainstorm")
async def api_create_brainstorm(req: brainstorm.CreateBrainstormReq) -> dict[str, Any]:
    try:
        sess, used_model = await brainstorm.create_session(req)
        return {"session": sess, "used_model": used_model}
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.get("/api/brainstorm/{session_id}")
def api_get_brainstorm(session_id: str) -> dict[str, Any]:
    sess = brainstorm.get_session(session_id)
    if not sess:
        raise HTTPException(status_code=404, detail="找不到该头脑风暴会话。")
    return {"session": sess}


@app.delete("/api/brainstorm/{session_id}")
def api_delete_brainstorm(session_id: str) -> dict[str, Any]:
    return {"deleted": brainstorm.delete_session(session_id)}


@app.post("/api/brainstorm/{session_id}/select")
def api_select_brainstorm_direction(session_id: str, req: brainstorm.SelectDirectionReq) -> dict[str, Any]:
    try:
        return {"session": brainstorm.select_direction(session_id, req.direction_id)}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/brainstorm/{session_id}/critique")
async def api_critique_brainstorm(session_id: str, req: brainstorm.CritiqueReq) -> dict[str, Any]:
    try:
        sess, used_model = await brainstorm.critique_session(session_id, req)
        return {"session": sess, "used_model": used_model}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/brainstorm/{session_id}/evolve")
async def api_evolve_brainstorm(session_id: str, req: brainstorm.EvolveReq) -> dict[str, Any]:
    try:
        sess, new_dir, used_model = await brainstorm.evolve_directions(session_id, req)
        return {"session": sess, "new_direction": new_dir, "used_model": used_model}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/brainstorm/{session_id}/discuss")
async def api_discuss_brainstorm(session_id: str, req: brainstorm.DiscussReq) -> dict[str, Any]:
    try:
        sess, used_model = await brainstorm.discuss_session(session_id, req)
        return {"session": sess, "used_model": used_model}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.put("/api/brainstorm/{session_id}/document")
def api_update_brainstorm_document(session_id: str, req: brainstorm.UpdateDocumentReq) -> dict[str, Any]:
    try:
        return {"session": brainstorm.update_document(session_id, req)}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@app.post("/api/brainstorm/{session_id}/promote-exploration")
def api_promote_brainstorm_exploration(session_id: str) -> dict[str, Any]:
    try:
        return brainstorm.promote_to_exploration(session_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@app.post("/api/brainstorm/{session_id}/roundtable")
async def api_brainstorm_roundtable(session_id: str, req: council.BrainstormRoundtableReq) -> dict[str, Any]:
    try:
        sess, result = await brainstorm.roundtable_session(session_id, req)
        return {"session": sess, "roundtable": result}
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


# ---- Round 5 Scientific Engines: Statistics, Publication Figures, Self-Healing Repro & Claim Entailment ----

_MAX_REPRO_UPLOAD_BYTES = 32 * 1024 * 1024


class StatsRunReq(BaseModel):
    test_type: str
    data: Any
    options: dict[str, Any] | None = None


class StatsFitReq(BaseModel):
    model_type: str
    x: list[float]
    y: list[float]
    options: dict[str, Any] | None = None


class FigureRenderReq(BaseModel):
    spec: dict[str, Any]
    include_png_base64: bool = True


class FigureExportPngReq(BaseModel):
    spec: dict[str, Any]
    dpi: int = 300
    filename: str | None = None


class FigureSaveToPaperReq(BaseModel):
    paper_id: str
    spec: dict[str, Any]
    label: str | None = None
    caption: str | None = None
    title: str | None = None


class ReproWritebackReq(BaseModel):
    project_id: str
    hypothesis_id: str
    repro_report: dict[str, Any]
    threshold_rule: dict[str, Any] | list[dict[str, Any]] | None = None


class AuditPaperCitationsReq(BaseModel):
    use_llm: bool = False
    top_k: int = 5


def _resolve_project_tabular_path(project_id: str, file_path: str) -> Path:
    pid = str(project_id or "").strip()
    rel = str(file_path or "").strip()
    if not pid:
        raise HTTPException(status_code=400, detail="project_id 不能为空。")
    if not rel:
        raise HTTPException(status_code=400, detail="file_path 不能为空。")
    project = storage.get_project(pid)
    if not project:
        raise HTTPException(status_code=404, detail="找不到该科研项目。")
    try:
        target = resolve_safe_path(project["cwd"], rel)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=f"非法文件路径：{exc}") from exc
    if not target.is_file() and "/" not in rel and "\\" not in rel:
        try:
            alt = resolve_safe_path(project["cwd"], f"data/{rel}")
            if alt.is_file():
                target = alt
        except ValueError:
            pass
    if not target.is_file():
        raise HTTPException(status_code=404, detail=f"项目工作区内找不到数据文件：{rel}")
    return target


async def _parse_repro_request(
    request: Request,
    *,
    require_task_spec: bool = False,
) -> tuple[Path, tempfile.TemporaryDirectory[str] | None, dict[str, Any] | None, int]:
    content_type = (request.headers.get("content-type") or "").lower()
    if "multipart/form-data" in content_type:
        form = await request.form()
        upload = form.get("file")
        if upload is None or not hasattr(upload, "read"):
            raise HTTPException(status_code=400, detail="请通过 multipart 字段 `file` 上传 CSV/TSV 文件。")
        raw = await upload.read()
        if not raw:
            raise HTTPException(status_code=400, detail="上传的数据文件为空。")
        if len(raw) > _MAX_REPRO_UPLOAD_BYTES:
            raise HTTPException(status_code=400, detail="上传的数据文件超过 32 MiB 限制。")
        raw_name = Path(getattr(upload, "filename", None) or "dataset.csv").name
        safe_name = re.sub(r"[^A-Za-z0-9._\-]+", "_", raw_name).strip("._-") or "dataset.csv"
        tmp_dir = tempfile.TemporaryDirectory(prefix="probelab_repro_")
        target = Path(tmp_dir.name) / safe_name
        target.write_bytes(raw)
        task_spec: dict[str, Any] | None = None
        max_repairs = 3
        if require_task_spec:
            raw_spec = form.get("task_spec")
            if not raw_spec:
                tmp_dir.cleanup()
                raise HTTPException(status_code=400, detail="缺少必填字段 `task_spec`。")
            try:
                parsed_spec = json.loads(str(raw_spec))
            except Exception as exc:
                tmp_dir.cleanup()
                raise HTTPException(status_code=400, detail=f"task_spec 不是合法 JSON：{exc}") from exc
            if not isinstance(parsed_spec, dict):
                tmp_dir.cleanup()
                raise HTTPException(status_code=400, detail="task_spec 必须是 JSON 对象。")
            task_spec = parsed_spec
            raw_mr = form.get("max_repairs")
            if raw_mr is not None and str(raw_mr).strip():
                try:
                    max_repairs = int(str(raw_mr).strip())
                except ValueError as exc:
                    tmp_dir.cleanup()
                    raise HTTPException(status_code=400, detail="max_repairs 必须是整数。") from exc
        return target, tmp_dir, task_spec, max(0, min(max_repairs, 8))

    try:
        body = await request.json()
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"请求体必须为合法 JSON 或 multipart/form-data：{exc}") from exc
    if not isinstance(body, dict):
        raise HTTPException(status_code=400, detail="JSON 请求体必须是对象。")
    target = _resolve_project_tabular_path(str(body.get("project_id") or ""), str(body.get("file_path") or ""))
    task_spec = None
    max_repairs = 3
    if require_task_spec:
        raw_spec = body.get("task_spec")
        if not isinstance(raw_spec, dict):
            raise HTTPException(status_code=400, detail="task_spec 必须是对象。")
        task_spec = raw_spec
        if body.get("max_repairs") is not None:
            try:
                max_repairs = int(body["max_repairs"])
            except (TypeError, ValueError) as exc:
                raise HTTPException(status_code=400, detail="max_repairs 必须是整数。") from exc
    return target, None, task_spec, max(0, min(max_repairs, 8))


@app.post("/api/stats/run")
def api_stats_run(req: StatsRunReq) -> dict[str, Any]:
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
                preferred = result.get("student") if rec == "student" and isinstance(result.get("student"), dict) else result["welch"]
                if isinstance(preferred.get("p"), (int, float)):
                    result["p_value"] = preferred["p"]
    return result


@app.post("/api/stats/fit")
def api_stats_fit(req: StatsFitReq) -> dict[str, Any]:
    try:
        result = stats_engine.fit_scientific_model(req.model_type, req.x, req.y, req.options or {})
    except (ValueError, KeyError, TypeError, ZeroDivisionError, ArithmeticError) as exc:
        raise HTTPException(status_code=400, detail=f"科学模型拟合失败：{exc}") from exc
    if isinstance(result, dict):
        result.setdefault("model_type", result.get("model") or req.model_type)
    return result


@app.post("/api/figures/render")
def api_figures_render(req: FigureRenderReq) -> dict[str, Any]:
    result = pub_figure.render_publication_figure(req.spec)
    if not result.get("ok"):
        raise HTTPException(status_code=400, detail=str(result.get("error") or "出版级图件渲染失败。"))
    if not req.include_png_base64:
        result.pop("png_base64", None)
    result.setdefault("format", "svg")
    return result


@app.post("/api/figures/export-png")
def api_figures_export_png(req: FigureExportPngReq) -> Response:
    dpi = int(req.dpi)
    if not 36 <= dpi <= 1200:
        raise HTTPException(status_code=400, detail="DPI 必须在 36 到 1200 之间。")
    try:
        png_bytes = pub_figure.render_png_preview_bytes(req.spec, dpi=dpi)
    except (ValueError, KeyError, TypeError) as exc:
        raise HTTPException(status_code=400, detail=f"PNG 导出失败：{exc}") from exc
    raw_name = (req.filename or str(req.spec.get("figure_type") or "figure")).strip()
    safe_stem = re.sub(r"[^A-Za-z0-9_\-.]+", "_", Path(raw_name).stem).strip("._-") or "figure"
    fname = f"{safe_stem}_{dpi}dpi.png"
    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={"Content-Disposition": f'attachment; filename="{fname}"'},
    )


@app.post("/api/figures/save-to-paper")
def api_figures_save_to_paper(req: FigureSaveToPaperReq) -> dict[str, Any]:
    paper = storage.get_paper_project(req.paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="找不到该论文项目。")
    bundle = pub_figure.build_paper_figure_bundle(req.spec)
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
        cand = raw_label if raw_label.startswith("fig:") else f"fig:{re.sub(r'[^a-zA-Z0-9_:\\-]+', '_', raw_label)}"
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
    return {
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


@app.post("/api/repro/profile-csv")
async def api_repro_profile_csv(request: Request) -> dict[str, Any]:
    target, tmp_dir, _, _ = await _parse_repro_request(request, require_task_spec=False)
    try:
        return await asyncio.to_thread(data_profiler.profile_tabular_file, target)
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=400, detail=f"表格数据剖析失败：{exc}") from exc
    finally:
        if tmp_dir is not None:
            tmp_dir.cleanup()


@app.post("/api/repro/self-healing-run")
async def api_repro_self_healing_run(request: Request) -> dict[str, Any]:
    target, tmp_dir, task_spec, max_repairs = await _parse_repro_request(request, require_task_spec=True)
    assert task_spec is not None
    try:
        profile = await asyncio.to_thread(data_profiler.profile_tabular_file, target)
        report = await asyncio.to_thread(
            self_healing_repro.run_and_verify_repro,
            target,
            task_spec,
            max_repairs=max_repairs,
        )
        exec_snapshot = dict(report)
        return {
            **report,
            "profile": profile,
            "execution": exec_snapshot,
            "dual_verify": report.get("dual_verification"),
            "reproduce_script": report.get("final_script") or "",
        }
    except (ValueError, KeyError, TypeError, OSError) as exc:
        raise HTTPException(status_code=400, detail=f"自愈复算执行失败：{exc}") from exc
    finally:
        if tmp_dir is not None:
            tmp_dir.cleanup()


@app.post("/api/repro/writeback-hypothesis")
def api_repro_writeback_hypothesis(req: ReproWritebackReq) -> dict[str, Any]:
    try:
        return self_healing_repro.writeback_repro_to_hypothesis(
            req.project_id,
            req.hypothesis_id,
            req.repro_report,
            threshold_rule=req.threshold_rule,
        )
    except ValueError as exc:
        msg = str(exc)
        code = 404 if "not found" in msg.lower() else 400
        raise HTTPException(status_code=code, detail=msg) from exc


@app.post("/api/papers/{paper_id}/audit-citations")
async def api_audit_paper_citations(
    paper_id: str,
    req: AuditPaperCitationsReq | None = Body(default=None),
) -> dict[str, Any]:
    paper = storage.get_paper_project(paper_id)
    if not paper:
        raise HTTPException(status_code=404, detail="找不到该论文项目。")
    opts = req or AuditPaperCitationsReq()
    tex_source = str(paper.get("manuscript_tex") or "")
    bib_text = str(paper.get("references_bib") or "")
    cwd = Path(paper["cwd"]) if paper.get("cwd") else None
    if not tex_source.strip() and cwd:
        for candidate in ("main.tex", "manuscript.tex"):
            candidate_path = cwd / candidate
            if candidate_path.is_file():
                tex_source = candidate_path.read_text(encoding="utf-8", errors="replace")
                break
    if not bib_text.strip() and cwd:
        bib_path = cwd / "references.bib"
        if bib_path.is_file():
            bib_text = bib_path.read_text(encoding="utf-8", errors="replace")

    project_id = str(paper.get("project_id") or "default")
    project_papers = storage.list_project_papers(project_id, limit=500)
    paper_chunks_by_id = {
        str(p["id"]): storage.list_paper_chunks(project_id, str(p["id"]))
        for p in project_papers
    }

    cfg = load_config()
    is_local_only = cfg.privacy.mode == "local_only"
    has_chat_model = bool(
        cfg.chat.api_key.strip()
        or (privacy.is_local_url(cfg.chat.base_url) and cfg.chat.model.strip())
    )
    llm_judge_fn = None
    if opts.use_llm:
        if is_local_only:
            def _blocked_judge(_claim: str, _ev: list[dict[str, Any]]) -> dict[str, Any]:
                raise RuntimeError("LLM judge must never execute in local_only mode.")

            llm_judge_fn = _blocked_judge
        elif has_chat_model:
            chat_cfg = cfg.chat

            def _sync_llm_judge(claim_text: str, evidence_items: list[dict[str, Any]]) -> dict[str, Any]:
                from .agents.llm_client import complete_chat

                ev_lines = [
                    f"[{idx}] ({ev.get('bib_key')}, p.{ev.get('page_number')}): {ev.get('exact_quote')}"
                    for idx, ev in enumerate(evidence_items)
                ]
                prompt = (
                    "Verify whether the manuscript claim is entailed by the cited paper quotes.\n"
                    f"Claim: {claim_text}\n"
                    "Quotes:\n" + "\n".join(ev_lines) + "\n"
                    'Reply strictly with JSON: {"verdict":"supported|partial|contradicted","confidence":0.0-1.0,"quote_index":0,"rationale":"..."}'
                )
                resp = asyncio.run(
                    complete_chat(
                        cfg=chat_cfg,
                        messages=[{"role": "user", "content": prompt}],
                        stream=False,
                        max_tokens=300,
                    )
                )
                raw = (resp.text or "").strip()
                m = re.search(r"\{.*\}", raw, re.S)
                return json.loads(m.group(0) if m else raw)

            llm_judge_fn = _sync_llm_judge

    return await asyncio.to_thread(
        claim_entailment.audit_paper_citations,
        tex_source,
        bib_text,
        project_papers,
        paper_chunks_by_id,
        llm_judge_fn=llm_judge_fn,
        local_only=is_local_only,
        top_k=max(1, min(int(opts.top_k), 12)),
    )


# ---- Round 6 Commercial Infrastructure Routers ----

app.include_router(onboarding_demo.router)
app.include_router(project_archive.router)
app.include_router(diagnostics_update.router)
app.include_router(licensing.router)


# ---- Serve built frontend when available (Production / Electron mode) ----

_FRONTEND_DIST_ENV = os.environ.get("PROBELAB_FRONTEND_DIST", "").strip()
_FRONTEND_DIST = Path(_FRONTEND_DIST_ENV).expanduser().resolve() if _FRONTEND_DIST_ENV else APP_ROOT / "frontend" / "dist"
if _FRONTEND_DIST.is_dir():
    app.mount("/", StaticFiles(directory=str(_FRONTEND_DIST), html=True), name="frontend")
