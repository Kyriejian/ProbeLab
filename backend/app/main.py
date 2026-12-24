"""FastAPI application exposing all DeepLab Scientific Research Agent REST and SSE APIs."""
from __future__ import annotations

from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any
from urllib.parse import quote

from fastapi import FastAPI, File, Form, HTTPException, Query, UploadFile, WebSocket
from starlette.middleware.trustedhost import TrustedHostMiddleware
from starlette.requests import Request
import re
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, ValidationError

from . import storage
from .agents.llm_client import list_models, test_connection
from .agents.paper_studio import DISCIPLINES, list_venues
from .agents.pipelines import CASE_GALLERY, NOVIX_FIVE_AGENTS, WORKFLOW_MODES
from .agents.runtime import execute_conversation_turn, resume_research
from .agents import background, brainstorm, cli_agents, council, discovery, exploration, literature, privacy
from .agents.tools import ToolExecutor
from .config import (
    APP_ROOT,
    DATA_ROOT,
    IMAGE_HISTORY_DIR,
    AppConfig,
    ChatModelConfig,
    PrivacyConfig,
    detect_hardware,
    detect_suggested_skill_dirs,
    load_config,
    normalize_base_url,
    public_config_dict,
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


app = FastAPI(title="ProbeLab Scientific Research Agent", version="2.0.0", lifespan=lifespan)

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
    return {
        "ok": True,
        "version": app.version,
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
        "hardware": detect_hardware(),
        "has_chat_api_key": bool(cfg.chat.api_key.strip()),
        "chat_model": cfg.chat.model,
        "image_model": cfg.image.model,
    }


@app.get("/api/meta")
def api_meta() -> dict[str, Any]:
    return {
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
    title: str | None = None
    workspace_mode: str | None = None
    workflow_mode: str | None = None
    execution_style: str | None = None
    topology: str | None = None
    compute_target: str | None = None
    model: str | None = None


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
        row["running"] = event_bus.get_run(row["id"]) is not None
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
        raise HTTPException(status_code=404, detail="Conversation not found.")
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
        raise HTTPException(status_code=404, detail="Conversation not found.")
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
        raise HTTPException(status_code=404, detail="Conversation not found.")
    return StreamingResponse(
        event_bus.subscribe(conversation_id),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "Connection": "keep-alive", "X-Accel-Buffering": "no"},
    )


# ---- Workspace Files & Scientific Export / PPTX Preview ----

def _conv_cwd(conversation_id: str) -> Path:
    conv = storage.get_conversation(conversation_id)
    if not conv:
        raise HTTPException(status_code=404, detail="Conversation not found.")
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
            raise HTTPException(status_code=404, detail="File not found.")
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
            raise HTTPException(status_code=404, detail="File not found.")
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
        raise HTTPException(status_code=404, detail="Skill not found.")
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
        raise HTTPException(status_code=404, detail="Image asset not found.")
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


# ---- Serve built frontend when available (Production / Electron mode) ----

_FRONTEND_DIST = APP_ROOT / "frontend" / "dist"
if _FRONTEND_DIST.is_dir():
    app.mount("/", StaticFiles(directory=str(_FRONTEND_DIST), html=True), name="frontend")
