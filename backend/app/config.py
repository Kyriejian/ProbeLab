"""Application configuration, dual-track LLM settings, and hardware detection."""
from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
from pathlib import Path
from threading import RLock
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator

IS_FROZEN = bool(getattr(sys, "frozen", False))


def default_user_data_root() -> Path:
    """Return an independent user-writable data root for frozen/portable builds."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or str(Path.home() / "AppData" / "Local")
        return (Path(base).expanduser() / "ProbeLab" / "data").resolve()
    if sys.platform == "darwin":
        return (Path.home() / "Library" / "Application Support" / "ProbeLab" / "data").resolve()
    xdg = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return (Path(xdg).expanduser() / "probelab").resolve()


def resolve_app_root() -> Path:
    if IS_FROZEN:
        meipass = getattr(sys, "_MEIPASS", None)
        if meipass:
            return Path(meipass).resolve()
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parents[2]


def resolve_data_root(app_root: Path | None = None) -> Path:
    explicit = (os.environ.get("PROBELAB_DATA_DIR") or os.environ.get("DEEPLAB_DATA_DIR") or "").strip()
    if explicit:
        return Path(explicit).expanduser().resolve()
    if IS_FROZEN:
        return default_user_data_root()
    return (app_root or resolve_app_root()).expanduser().resolve()


def data_root_fingerprint(root: Path | None = None) -> str:
    target = str((root or DATA_ROOT).expanduser().resolve())
    if os.name == "nt":
        target = target.lower()
    return hashlib.sha256(target.encode("utf-8")).hexdigest()[:16]


def resolve_external_python() -> str | None:
    """Return a real Python interpreter path, NEVER the frozen ProbeLab host executable."""
    if not IS_FROZEN:
        return sys.executable
    self_exe = Path(sys.executable).resolve()
    candidates: list[str] = []
    env_py = (os.environ.get("PROBELAB_PYTHON") or "").strip()
    if env_py:
        candidates.append(env_py)
    for name in ("python", "python3"):
        found = shutil.which(name)
        if found:
            candidates.append(found)
    for cand in candidates:
        p = Path(cand)
        if not p.is_file():
            continue
        try:
            rp = p.resolve()
        except OSError:
            continue
        if rp == self_exe:
            continue
        # Skip Microsoft Store zero-byte execution alias stub
        if "windowsapps" in str(rp).lower():
            try:
                if rp.stat().st_size == 0:
                    continue
            except OSError:
                continue
        return str(rp)
    return None


def read_bundled_agent_script(filename: str, fallback_file: str | None = None) -> bytes:
    """Read standalone .py source for exported audit scripts in both source and frozen builds."""
    bundled = APP_ROOT / "bundled_scripts" / filename
    if bundled.is_file():
        return bundled.read_bytes()
    if fallback_file:
        fb = Path(fallback_file)
        if fb.is_file() and fb.suffix.lower() == ".py":
            return fb.read_bytes()
    raise FileNotFoundError(f"无法读取内置复算脚本源码：{filename}")


APP_ROOT = resolve_app_root()
DATA_ROOT = resolve_data_root(APP_ROOT)
DATA_ROOT_FINGERPRINT = data_root_fingerprint(DATA_ROOT)
RUNTIME_DIR = DATA_ROOT / "runtime"
WORKSPACES_DIR = DATA_ROOT / "workspaces"
DEFAULT_SKILLS_DIR = APP_ROOT / "skills"
USER_SKILLS_DIR = DATA_ROOT / "skills"
IMAGE_HISTORY_DIR = RUNTIME_DIR / "image_history"
CONFIG_PATH = RUNTIME_DIR / "config.json"

_LOCK = RLock()


class ChatModelConfig(BaseModel):
    provider_type: Literal["openai", "anthropic"] = "openai"
    base_url: str = "https://api.openai.com/v1"
    api_key: str = ""
    model: str = "gpt-4o"
    context_window: int = Field(default=256000, ge=8192, le=2000000)
    temperature: float = Field(default=0.3, ge=0.0, le=2.0)
    max_turns: int = Field(default=40, ge=1, le=160)


class ModelProfile(BaseModel):
    id: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=80)
    vendor: str = Field(default="custom", max_length=32)
    provider_type: Literal["openai", "anthropic"] = "openai"
    base_url: str = "https://api.openai.com/v1"
    api_key: str = ""
    model: str = "gpt-4o"
    role_hint: str = Field(default="综合科研推演与交叉核验", max_length=140)
    temperature: float = Field(default=0.35, ge=0.0, le=2.0)
    context_window: int = Field(default=128000, ge=8192, le=2000000)
    enabled: bool = True
    is_local: bool = False


class CliAgentConfig(BaseModel):
    id: str = Field(..., min_length=1, max_length=64)
    name: str = Field(..., min_length=1, max_length=80)
    kind: Literal["claude", "codex", "opencode", "agy", "pi", "gemini", "custom"] = "custom"
    executable: str = Field(default="", max_length=260)
    enabled: bool = True
    default_model: str = Field(default="", max_length=120)
    models: list[str] = Field(default_factory=list)
    permission_mode: Literal["ask", "workspace", "full_access"] = "workspace"
    effort: Literal["low", "medium", "high", "max"] = "high"
    role_hint: str = Field(default="本机 CLI 全能科研执行与专业计算工具调用", max_length=160)
    api_key: str = ""
    api_key_env: str = Field(default="", max_length=64)
    base_url: str = ""
    base_url_env: str = Field(default="", max_length=64)
    extra_args: list[str] = Field(default_factory=list)
    extra_env: dict[str, str] = Field(default_factory=dict)
    command_template: str = Field(default="", max_length=400)
    timeout_sec: int = Field(default=600, ge=30, le=3600)
    is_local: bool = False


def default_cli_agents() -> list[CliAgentConfig]:
    return [
        CliAgentConfig(
            id="claude",
            name="Claude Code",
            kind="claude",
            executable="",
            enabled=True,
            default_model="claude-sonnet-4-6",
            models=["claude-sonnet-4-6", "claude-opus-4-6", "claude-3-7-sonnet-20250219", "claude-3-5-haiku-latest"],
            permission_mode="workspace",
            effort="high",
            role_hint="严苛同行评议、代码架构与科研实验编排",
            api_key_env="ANTHROPIC_API_KEY",
            base_url_env="ANTHROPIC_BASE_URL",
        ),
        CliAgentConfig(
            id="codex",
            name="OpenAI Codex",
            kind="codex",
            executable="",
            enabled=True,
            default_model="gpt-5.3-codex",
            models=["gpt-5.4", "gpt-5.3-codex", "o3", "o4-mini", "gpt-4.1"],
            permission_mode="workspace",
            effort="high",
            role_hint="计算建模脚本、DFT/MD 管线自动化与严格基准验证",
            api_key_env="OPENAI_API_KEY",
            base_url_env="OPENAI_BASE_URL",
        ),
        CliAgentConfig(
            id="opencode",
            name="OpenCode",
            kind="opencode",
            executable="",
            enabled=True,
            default_model="deepseek/deepseek-reasoner",
            models=["deepseek/deepseek-reasoner", "deepseek/deepseek-chat", "openai/gpt-4o", "anthropic/claude-sonnet-4-5"],
            permission_mode="workspace",
            effort="high",
            role_hint="开源多模型 CLI 协同与跨仓库工程实现",
            api_key_env="OPENAI_API_KEY",
            base_url_env="OPENAI_BASE_URL",
        ),
        CliAgentConfig(
            id="agy",
            name="Antigravity (AGY)",
            kind="agy",
            executable="",
            enabled=True,
            default_model="",
            models=["Gemini Pro", "Gemini Flash", "Claude Sonnet"],
            permission_mode="workspace",
            effort="high",
            role_hint="全栈自主科研探索、跨模态工具编排与实验闭环",
            api_key_env="GEMINI_API_KEY",
        ),
        CliAgentConfig(
            id="pi",
            name="Pi Agent",
            kind="pi",
            executable="",
            enabled=True,
            default_model="openai/gpt-4o",
            models=["openai/gpt-4o", "deepseek/deepseek-reasoner", "anthropic/claude-sonnet-4-5", "google/gemini-2.5-pro"],
            permission_mode="workspace",
            effort="high",
            role_hint="轻量高速终端编码、数据处理与扩展插件调用",
            api_key_env="OPENAI_API_KEY",
            base_url_env="OPENAI_BASE_URL",
        ),
        CliAgentConfig(
            id="gemini",
            name="Gemini CLI",
            kind="gemini",
            executable="",
            enabled=True,
            default_model="gemini-2.5-pro",
            models=["gemini-2.5-pro", "gemini-2.5-flash"],
            permission_mode="workspace",
            effort="high",
            role_hint="超长上下文文献综合与多学科推理",
            api_key_env="GEMINI_API_KEY",
        ),
    ]


class PrivacyTermRule(BaseModel):
    term: str = Field(..., min_length=1, max_length=160)
    category: Literal["compound", "project", "method", "entity", "custom"] = "custom"
    alias: str = Field(default="", max_length=64)


class PrivacyConfig(BaseModel):
    mode: Literal["off", "shield", "local_only"] = "shield"
    send_no_train_headers: bool = True
    mask_file_paths: bool = True
    mask_pii: bool = True
    mask_bio_sequences: bool = True
    mask_smiles: bool = False
    mask_custom_terms: bool = True
    obfuscate_numbers: bool = False
    restore_in_response: bool = True
    custom_terms: list[PrivacyTermRule] = Field(default_factory=list)


VENDOR_PRESETS: list[dict[str, Any]] = [
    {
        "vendor": "deepseek",
        "label": "DeepSeek",
        "provider_type": "openai",
        "base_url": "https://api.deepseek.com/v1",
        "default_model": "deepseek-reasoner",
        "suggested_models": ["deepseek-reasoner", "deepseek-chat"],
        "role_hint": "深度数学/逻辑推演与反演推理",
        "is_local": False,
    },
    {
        "vendor": "openai",
        "label": "OpenAI GPT",
        "provider_type": "openai",
        "base_url": "https://api.openai.com/v1",
        "default_model": "gpt-4o",
        "suggested_models": ["gpt-4o", "o3-mini", "gpt-4.1"],
        "role_hint": "跨学科方案综合与实验设计",
        "is_local": False,
    },
    {
        "vendor": "anthropic",
        "label": "Anthropic Claude",
        "provider_type": "anthropic",
        "base_url": "https://api.anthropic.com",
        "default_model": "claude-3-7-sonnet-20250219",
        "suggested_models": ["claude-3-7-sonnet-20250219", "claude-sonnet-4-20250514"],
        "role_hint": "严苛同行评议与论文逻辑批判",
        "is_local": False,
    },
    {
        "vendor": "gemini",
        "label": "Google Gemini (OpenAI 兼容)",
        "provider_type": "openai",
        "base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
        "default_model": "gemini-2.5-pro",
        "suggested_models": ["gemini-2.5-pro", "gemini-2.5-flash"],
        "role_hint": "超长文献综合与跨领域迁移灵感",
        "is_local": False,
    },
    {
        "vendor": "qwen",
        "label": "通义千问 Qwen (DashScope)",
        "provider_type": "openai",
        "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "default_model": "qwen-max",
        "suggested_models": ["qwen-max", "qwq-plus", "qwen-plus"],
        "role_hint": "中文科研综述与工程落地评估",
        "is_local": False,
    },
    {
        "vendor": "ollama",
        "label": "Ollama 本机私有模型 (零外发)",
        "provider_type": "openai",
        "base_url": "http://127.0.0.1:11434/v1",
        "default_model": "deepseek-r1:14b",
        "suggested_models": ["deepseek-r1:14b", "qwen2.5:14b", "llama3.3:70b"],
        "role_hint": "本机离线高密级数据推理与核验",
        "is_local": True,
    },
]


class ImageModelConfig(BaseModel):
    use_chat_credentials: bool = True
    base_url: str = "https://api.openai.com/v1"
    api_key: str = ""
    model: str = "gpt-image-1"
    default_size: str = "1024x1024"
    default_count: int = Field(default=1, ge=1, le=4)


_HEX_COLOR_RE = re.compile(r"^#(?:[0-9a-fA-F]{3}|[0-9a-fA-F]{6})$")


class AppearanceConfig(BaseModel):
    preset: str = Field(default="percho", max_length=32)
    accent_color: str = "#18181b"
    surface_tint: Literal["pure", "soft", "warm", "custom"] = "pure"
    custom_bg: str = "#ffffff"
    font_scale: Literal["compact", "normal", "comfortable"] = "normal"
    splash_enabled: bool = False
    brand_name: str = Field(default="ProbeLab", max_length=40)
    hero_slogan: str = Field(default="严谨、可复现的科研工作台", max_length=80)

    @field_validator("accent_color", "custom_bg")
    @classmethod
    def _validate_hex_color(cls, value: str) -> str:
        cleaned = (value or "").strip()
        if not _HEX_COLOR_RE.fullmatch(cleaned):
            raise ValueError("颜色值须为标准十六进制格式（例如 #18181b）。")
        return cleaned.lower()

    @field_validator("preset", "brand_name", "hero_slogan")
    @classmethod
    def _strip_text(cls, value: str) -> str:
        return (value or "").strip()


class ToolModelConfig(BaseModel):
    enabled: bool = False
    profile_id: str = Field(default="primary", max_length=64)
    use_for_titles: bool = True
    use_for_knowledge_distill: bool = True
    use_for_side_chat: bool = False
    use_for_plan_revise: bool = False


class AppConfig(BaseModel):
    chat: ChatModelConfig = Field(default_factory=ChatModelConfig)
    image: ImageModelConfig = Field(default_factory=ImageModelConfig)
    tool_model: ToolModelConfig = Field(default_factory=ToolModelConfig)
    appearance: AppearanceConfig = Field(default_factory=AppearanceConfig)
    model_pool: list[ModelProfile] = Field(default_factory=list)
    cli_agents: list[CliAgentConfig] = Field(default_factory=default_cli_agents)
    privacy: PrivacyConfig = Field(default_factory=PrivacyConfig)
    default_workspace: str = str(WORKSPACES_DIR / "default")
    extra_skill_dirs: list[str] = Field(default_factory=list)
    disabled_skills: list[str] = Field(default_factory=list)
    theme: Literal["dark", "light", "system"] = "light"
    locale: Literal["zh-CN", "en-US"] = "zh-CN"


def ensure_directories() -> None:
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    WORKSPACES_DIR.mkdir(parents=True, exist_ok=True)
    (WORKSPACES_DIR / "default").mkdir(parents=True, exist_ok=True)
    if not IS_FROZEN:
        DEFAULT_SKILLS_DIR.mkdir(parents=True, exist_ok=True)
    if DATA_ROOT != APP_ROOT:
        USER_SKILLS_DIR.mkdir(parents=True, exist_ok=True)
    IMAGE_HISTORY_DIR.mkdir(parents=True, exist_ok=True)


def normalize_base_url(url: str) -> str:
    raw = (url or "").strip().rstrip("/")
    if not raw:
        return "https://api.openai.com/v1"
    if not raw.startswith(("http://", "https://")):
        raw = "https://" + raw
    return raw


def mask_secret(value: str | None) -> str:
    if value is None:
        return ""
    val = str(value).strip()
    if not val:
        return ""
    if len(val) <= 10:
        return "*" * len(val)
    if len(val) <= 16:
        return f"{val[:2]}***{val[-2:]}"
    return f"{val[:4]}...{val[-4:]}"


def load_config() -> AppConfig:
    ensure_directories()
    with _LOCK:
        if CONFIG_PATH.is_file():
            try:
                data = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
                cfg = AppConfig.model_validate(data)
            except Exception:
                cfg = AppConfig()
        else:
            cfg = AppConfig()
            # Seed from environment variables if present on first run
            if DATA_ROOT == APP_ROOT and os.environ.get("OPENAI_API_KEY"):
                cfg.chat.api_key = os.environ["OPENAI_API_KEY"]
            if os.environ.get("OPENAI_BASE_URL"):
                cfg.chat.base_url = normalize_base_url(os.environ["OPENAI_BASE_URL"])
            if os.environ.get("PROBELAB_MODEL") or os.environ.get("DEEPLAB_MODEL"):
                cfg.chat.model = os.environ.get("PROBELAB_MODEL") or os.environ["DEEPLAB_MODEL"]
            save_config(cfg)
        return cfg


def save_config(cfg: AppConfig) -> AppConfig:
    ensure_directories()
    cfg.chat.base_url = normalize_base_url(cfg.chat.base_url)
    cfg.image.base_url = normalize_base_url(cfg.image.base_url)
    for mp in cfg.model_pool:
        mp.base_url = normalize_base_url(mp.base_url)
    with _LOCK:
        tmp = CONFIG_PATH.with_suffix(".tmp")
        tmp.write_text(cfg.model_dump_json(indent=2), encoding="utf-8")
        tmp.replace(CONFIG_PATH)
    return cfg


def resolve_model_profile(cfg: AppConfig, profile_id: str) -> tuple[ChatModelConfig, ModelProfile] | None:
    """Resolve either 'primary' (default chat config) or a named entry in model_pool."""
    if profile_id == "primary":
        primary_profile = ModelProfile(
            id="primary",
            name=f"主模型 · {cfg.chat.model}",
            vendor="primary",
            provider_type=cfg.chat.provider_type,
            base_url=cfg.chat.base_url,
            api_key=cfg.chat.api_key,
            model=cfg.chat.model,
            role_hint="主模型综合科研推演",
            temperature=cfg.chat.temperature,
            context_window=cfg.chat.context_window,
            enabled=True,
            is_local=cfg.chat.base_url.startswith(("http://127.0.0.1", "http://localhost")),
        )
        return cfg.chat.model_copy(), primary_profile
    for mp in cfg.model_pool:
        if mp.id == profile_id:
            chat_cfg = ChatModelConfig(
                provider_type=mp.provider_type,
                base_url=mp.base_url,
                api_key=mp.api_key,
                model=mp.model,
                context_window=mp.context_window,
                temperature=mp.temperature,
                max_turns=cfg.chat.max_turns,
            )
            return chat_cfg, mp
    return None


def resolve_tool_model(cfg: AppConfig, purpose: str = "general") -> ChatModelConfig:
    """Return configured lightweight Tool Model if enabled for `purpose`, else fallback to primary chat model."""
    tm = cfg.tool_model
    if not tm.enabled or not tm.profile_id or tm.profile_id == "primary":
        return cfg.chat.model_copy()
    flag_map = {
        "title": tm.use_for_titles,
        "knowledge_distill": tm.use_for_knowledge_distill,
        "side_chat": tm.use_for_side_chat,
        "plan_revise": tm.use_for_plan_revise,
    }
    if purpose in flag_map and not flag_map[purpose]:
        return cfg.chat.model_copy()
    pair = resolve_model_profile(cfg, tm.profile_id)
    return pair[0] if pair else cfg.chat.model_copy()


def public_model_profile(mp: ModelProfile) -> dict[str, Any]:
    return {
        "id": mp.id,
        "name": mp.name,
        "vendor": mp.vendor,
        "provider_type": mp.provider_type,
        "base_url": mp.base_url,
        "has_api_key": bool(mp.api_key.strip()) or mp.is_local,
        "api_key_preview": mask_secret(mp.api_key),
        "model": mp.model,
        "role_hint": mp.role_hint,
        "temperature": mp.temperature,
        "context_window": mp.context_window,
        "enabled": mp.enabled,
        "is_local": mp.is_local,
    }


def public_cli_agent(agent: CliAgentConfig) -> dict[str, Any]:
    return {
        "id": agent.id,
        "name": agent.name,
        "kind": agent.kind,
        "executable": agent.executable,
        "enabled": agent.enabled,
        "default_model": agent.default_model,
        "models": list(agent.models),
        "permission_mode": agent.permission_mode,
        "effort": agent.effort,
        "role_hint": agent.role_hint,
        "has_api_key": bool(agent.api_key.strip()),
        "api_key_preview": mask_secret(agent.api_key),
        "api_key_env": agent.api_key_env,
        "base_url": agent.base_url,
        "base_url_env": agent.base_url_env,
        "extra_args": list(agent.extra_args),
        "extra_env": dict(agent.extra_env),
        "command_template": agent.command_template,
        "timeout_sec": agent.timeout_sec,
        "is_local": agent.is_local,
    }


def public_config_dict(cfg: AppConfig) -> dict[str, Any]:
    """Return config safe for frontend display (never exposes raw API keys)."""
    return {
        "chat": {
            "provider_type": cfg.chat.provider_type,
            "base_url": cfg.chat.base_url,
            "has_api_key": bool(cfg.chat.api_key.strip()),
            "api_key_preview": mask_secret(cfg.chat.api_key),
            "model": cfg.chat.model,
            "context_window": cfg.chat.context_window,
            "temperature": cfg.chat.temperature,
            "max_turns": cfg.chat.max_turns,
        },
        "image": {
            "use_chat_credentials": cfg.image.use_chat_credentials,
            "base_url": cfg.image.base_url,
            "has_api_key": bool(
                (cfg.chat.api_key if cfg.image.use_chat_credentials else cfg.image.api_key).strip()
            ),
            "api_key_preview": mask_secret(
                cfg.chat.api_key if cfg.image.use_chat_credentials else cfg.image.api_key
            ),
            "model": cfg.image.model,
            "default_size": cfg.image.default_size,
            "default_count": cfg.image.default_count,
        },
        "model_pool": [public_model_profile(mp) for mp in cfg.model_pool],
        "cli_agents": [public_cli_agent(a) for a in cfg.cli_agents],
        "tool_model": cfg.tool_model.model_dump(),
        "vendor_presets": VENDOR_PRESETS,
        "privacy": cfg.privacy.model_dump(),
        "default_workspace": cfg.default_workspace,
        "extra_skill_dirs": cfg.extra_skill_dirs,
        "disabled_skills": cfg.disabled_skills,
        "theme": cfg.theme,
        "locale": cfg.locale,
        "appearance": cfg.appearance.model_dump(),
    }


def _parse_extra_skill_dir_env() -> list[tuple[str, Path]]:
    """Parse optional external skill directories from PROBELAB_EXTRA_SKILL_DIRS.

    Entries are separated by `os.pathsep` and may use either `label=path` or plain `path`.
    """
    raw = (os.environ.get("PROBELAB_EXTRA_SKILL_DIRS") or "").strip()
    if not raw:
        return []
    entries: list[tuple[str, Path]] = []
    for item in raw.split(os.pathsep):
        cleaned = item.strip()
        if not cleaned:
            continue
        if "=" in cleaned:
            label, path_str = cleaned.split("=", 1)
            label = label.strip() or Path(path_str.strip()).name or "External Skills"
            path_val = path_str.strip()
        else:
            path_val = cleaned
            label = Path(path_val).name or "External Skills"
        if path_val:
            entries.append((label, Path(path_val).expanduser()))
    return entries


def detect_suggested_skill_dirs() -> list[dict[str, Any]]:
    """Detect built-in, user-data, and explicitly configured skill directories."""
    if IS_FROZEN:
        candidates: list[tuple[str, Path]] = [
            ("内置科研技能", DEFAULT_SKILLS_DIR),
            ("用户数据目录技能", USER_SKILLS_DIR),
        ]
    else:
        candidates = [
            ("Project Built-in Skills", DEFAULT_SKILLS_DIR),
        ]
        if USER_SKILLS_DIR != DEFAULT_SKILLS_DIR:
            candidates.append(("User Data Skills", USER_SKILLS_DIR))
        candidates.extend(_parse_extra_skill_dir_env())
    results: list[dict[str, Any]] = []
    seen: set[Path] = set()
    for label, path in candidates:
        if path.is_dir():
            resolved = path.resolve()
            if resolved in seen:
                continue
            seen.add(resolved)
            count = sum(1 for p in path.iterdir() if p.is_dir() and (p / "SKILL.md").is_file())
            results.append({"label": label, "path": str(path), "skill_count": count})
    return results


def detect_hardware() -> dict[str, Any]:
    gpu_available = False
    gpu_name: str | None = None
    nvidia_smi = shutil.which("nvidia-smi")
    if nvidia_smi:
        try:
            proc = subprocess.run(
                [nvidia_smi, "--query-gpu=name", "--format=csv,noheader"],
                capture_output=True,
                text=True,
                timeout=3,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                gpu_available = True
                gpu_name = proc.stdout.strip().splitlines()[0].strip()
        except Exception:
            pass
    ext_py = resolve_external_python()
    return {
        "os": f"{platform.system()} {platform.release()}",
        "arch": platform.machine(),
        "python": sys.version.split()[0],
        "cpu_count": os.cpu_count() or 1,
        "gpu_available": gpu_available,
        "gpu_name": gpu_name,
        "frozen": IS_FROZEN,
        "external_python_available": bool(ext_py),
    }
