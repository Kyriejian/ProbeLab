"""Application configuration, dual-track LLM settings, and hardware detection."""
from __future__ import annotations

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

APP_ROOT = Path(__file__).resolve().parents[2]
DATA_ROOT = Path(os.environ.get("PROBELAB_DATA_DIR") or os.environ.get("DEEPLAB_DATA_DIR") or APP_ROOT).expanduser().resolve()
RUNTIME_DIR = DATA_ROOT / "runtime"
WORKSPACES_DIR = DATA_ROOT / "workspaces"
DEFAULT_SKILLS_DIR = APP_ROOT / "skills"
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
    splash_enabled: bool = True
    brand_name: str = Field(default="ProbeLab", max_length=40)
    hero_slogan: str = Field(default="做你所想，严谨致知", max_length=80)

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


class AppConfig(BaseModel):
    chat: ChatModelConfig = Field(default_factory=ChatModelConfig)
    image: ImageModelConfig = Field(default_factory=ImageModelConfig)
    appearance: AppearanceConfig = Field(default_factory=AppearanceConfig)
    default_workspace: str = str(WORKSPACES_DIR / "default")
    extra_skill_dirs: list[str] = Field(default_factory=list)
    disabled_skills: list[str] = Field(default_factory=list)
    theme: Literal["dark", "light", "system"] = "light"
    locale: Literal["zh-CN", "en-US"] = "zh-CN"


def ensure_directories() -> None:
    RUNTIME_DIR.mkdir(parents=True, exist_ok=True)
    WORKSPACES_DIR.mkdir(parents=True, exist_ok=True)
    (WORKSPACES_DIR / "default").mkdir(parents=True, exist_ok=True)
    DEFAULT_SKILLS_DIR.mkdir(parents=True, exist_ok=True)
    IMAGE_HISTORY_DIR.mkdir(parents=True, exist_ok=True)


def normalize_base_url(url: str) -> str:
    raw = (url or "").strip().rstrip("/")
    if not raw:
        return "https://api.openai.com/v1"
    if not raw.startswith(("http://", "https://")):
        raw = "https://" + raw
    return raw


def mask_secret(value: str) -> str:
    val = (value or "").strip()
    if not val:
        return ""
    if len(val) <= 8:
        return "*" * len(val)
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
    with _LOCK:
        tmp = CONFIG_PATH.with_suffix(".tmp")
        tmp.write_text(cfg.model_dump_json(indent=2), encoding="utf-8")
        tmp.replace(CONFIG_PATH)
    return cfg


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
        "default_workspace": cfg.default_workspace,
        "extra_skill_dirs": cfg.extra_skill_dirs,
        "disabled_skills": cfg.disabled_skills,
        "theme": cfg.theme,
        "locale": cfg.locale,
        "appearance": cfg.appearance.model_dump(),
    }


def detect_suggested_skill_dirs() -> list[dict[str, Any]]:
    """Detect existing local standard SKILL.md repositories the user can mount."""
    home = Path.home()
    candidates = [
        ("Project Built-in Skills", DEFAULT_SKILLS_DIR),
        ("DeepLab Local Skills (198+)", home / "AppData" / "Local" / "DeepLab" / "ExternalAPI" / "local_skills"),
        ("User Shared .agents Skills", home / ".agents" / "skills"),
        ("Antigravity Global Skills", home / ".gemini" / "config" / "skills"),
    ]
    results: list[dict[str, Any]] = []
    for label, path in candidates:
        if path.is_dir():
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
    return {
        "os": f"{platform.system()} {platform.release()}",
        "arch": platform.machine(),
        "python": sys.version.split()[0],
        "cpu_count": os.cpu_count() or 1,
        "gpu_available": gpu_available,
        "gpu_name": gpu_name,
    }
