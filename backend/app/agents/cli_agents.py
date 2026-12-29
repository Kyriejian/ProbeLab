"""ProbeLab External CLI Agent Runtime & Scientific Tool Bridge.

Drives user-installed CLI agents (Claude Code, OpenAI Codex, OpenCode, AGY, Pi,
Gemini CLI, or custom CLI tools) directly inside ProbeLab workspaces with:
- Auto-detection of installed binaries & versions on Windows/macOS/Linux
- Optional per-agent API key & Base URL environment injection (never logged)
- ProbeLab Bridge context file (.probelab/bridge.json) + env vars so CLI agents
  can invoke local scientific computing tools (DFT/VASP/QE/ORCA/MD/PyMOL/Python)
  and push newly generated figures, 3D structures, and data tables straight into
  ProbeLab's Split File Workbench
- Reversible Privacy Shield prompt sanitization & output restoration
- Optional ORCA-style Git worktree isolation for parallel agent execution
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import shlex
import shutil
import subprocess
import tempfile
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Awaitable, Callable

from ..config import AppConfig, CliAgentConfig, PrivacyConfig, load_config, public_cli_agent
from ..files.workspace_fs import detect_preview_kind
from .privacy import PrivacyBlockedError, PrivacySession, StreamingRestorer, is_local_url, record_audit

_PROBE_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_PROBE_TTL_SEC = 45.0

_ARTIFACT_EXTS = {
    ".png", ".jpg", ".jpeg", ".webp", ".svg", ".pdf",
    ".csv", ".tsv", ".xlsx", ".json", ".html",
    ".md", ".tex", ".pptx", ".docx",
    ".pdb", ".cif", ".mmcif", ".mol2", ".sdf", ".xyz",
    ".nii", ".gz", ".dcm", ".stl", ".obj", ".ply", ".npy", ".npz",
}

_KIND_DEFAULT_BINARIES: dict[str, list[str]] = {
    "claude": ["claude"],
    "codex": ["codex"],
    "opencode": ["opencode"],
    "agy": ["agy"],
    "pi": ["pi"],
    "gemini": ["gemini"],
}

def _safe_home() -> Path | None:
    try:
        return Path.home()
    except RuntimeError:
        return None


_HOME = _safe_home()
_KIND_FALLBACK_PATHS: dict[str, list[Path]] = (
    {
        "claude": [_HOME / ".local" / "bin" / "claude.exe", _HOME / ".local" / "bin" / "claude"],
        "codex": [
            _HOME / "AppData" / "Local" / "Programs" / "OpenAI" / "Codex" / "bin" / "codex.exe",
            _HOME / ".local" / "bin" / "codex",
        ],
        "agy": [_HOME / ".local" / "agy" / "bin" / "agy.exe", _HOME / ".local" / "bin" / "agy"],
        "pi": [_HOME / ".pi" / "agent" / "bin" / "pi.ps1", _HOME / ".pi" / "agent" / "bin" / "pi"],
        "opencode": [_HOME / ".opencode" / "bin" / "opencode.exe", _HOME / ".local" / "bin" / "opencode"],
        "gemini": [_HOME / "AppData" / "Roaming" / "npm" / "gemini.cmd"],
    }
    if _HOME is not None
    else {}
)

_INSTALL_HINTS: dict[str, str] = {
    "claude": "npm install -g @anthropic-ai/claude-code",
    "codex": "npm install -g @openai/codex",
    "opencode": "npm install -g opencode-ai",
    "agy": "安装 Antigravity CLI 并将 agy 加入系统 PATH",
    "pi": "npm install -g @mariozechner/pi-coding-agent",
    "gemini": "npm install -g @google/gemini-cli",
    "custom": "填写本机任意可执行命令或脚本路径",
}

_MODEL_META_HINTS: dict[str, str] = {
    "claude-sonnet-4-6": "200k ctx · 64k out",
    "claude-opus-4-6": "200k ctx · 64k out",
    "claude-3-7-sonnet-20250219": "200k ctx · 64k out",
    "claude-3-5-haiku-latest": "200k ctx · 8k out",
    "gpt-5.4": "400k ctx · high reasoning",
    "gpt-5.3-codex": "256k ctx · coding",
    "o3": "200k ctx · deep reasoning",
    "o4-mini": "200k ctx · fast reasoning",
    "gpt-4.1": "1M ctx · 32k out",
    "deepseek/deepseek-reasoner": "128k ctx · R1 thinking",
    "deepseek/deepseek-chat": "128k ctx · V3",
    "gemini-2.5-pro": "1M ctx · 64k out",
    "gemini-2.5-flash": "1M ctx · fast",
}


@dataclass
class CliRunResult:
    agent_id: str
    agent_name: str
    kind: str
    model: str
    effort: str
    permission_mode: str
    cwd: str
    text: str = ""
    stdout: str = ""
    stderr: str = ""
    exit_code: int = 0
    elapsed_ms: int = 0
    command_preview: str = ""
    artifacts: list[dict[str, Any]] = field(default_factory=list)
    privacy_report: dict[str, Any] = field(default_factory=dict)
    worktree_path: str = ""
    error: str = ""


def _resolve_binary(agent: CliAgentConfig) -> str | None:
    raw = (agent.executable or "").strip()
    if raw:
        p = Path(raw).expanduser()
        if p.is_file():
            return str(p)
        found = shutil.which(raw)
        if found:
            return found
        return None
    for cand in _KIND_DEFAULT_BINARIES.get(agent.kind, []):
        found = shutil.which(cand)
        if found:
            return found
    for fallback in _KIND_FALLBACK_PATHS.get(agent.kind, []):
        if fallback.is_file():
            return str(fallback)
    return None


def _wrap_executable_argv(resolved: str) -> list[str]:
    """Convert resolved binary into an OS-safe argv prefix (handles Windows .ps1/.cmd/.bat)."""
    low = resolved.lower()
    if os.name == "nt":
        if low.endswith(".ps1"):
            return ["powershell.exe", "-NoProfile", "-ExecutionPolicy", "Bypass", "-File", resolved]
        if low.endswith((".cmd", ".bat")):
            return ["cmd.exe", "/c", resolved]
    return [resolved]


def _probe_version(resolved: str, kind: str) -> str:
    try:
        argv = _wrap_executable_argv(resolved) + (["--help"] if kind == "agy" else ["--version"])
        proc = subprocess.run(
            argv,
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=3,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        out = (proc.stdout or proc.stderr or "").strip()
        if not out:
            return "installed"
        for line in out.splitlines():
            clean = line.strip()
            if not clean or clean.lower().startswith("warning:"):
                continue
            m = re.search(r"(\d+\.\d+\.\d+[\w.\-]*)", clean)
            if m:
                return f"v{m.group(1)}"
            if kind == "agy" and "agy" in clean.lower():
                return "installed"
            return clean[:48]
        return "installed"
    except Exception:
        return "installed"


def _friendly_model_label(model_id: str) -> str:
    """Turn slugs like 'opencode/deepseek-v4.1-flash-free' into crisp display labels."""
    tail = model_id.split("/")[-1]
    parts = [p for p in tail.split("-") if p]
    out: list[str] = []
    for p in parts:
        low = p.lower()
        if low == "deepseek":
            out.append("DeepSeek")
        elif low == "gpt":
            out.append("GPT")
        elif low == "claude":
            out.append("Claude")
        elif low == "qwen" or low.startswith("qwen"):
            out.append("Qwen" + p[4:])
        elif low == "glm":
            out.append("GLM")
        elif low == "hy3" or low.startswith("hy"):
            out.append("Hy" + p[2:])
        elif low in {"vl", "r1", "ai"}:
            out.append(low.upper())
        elif re.fullmatch(r"v?\d+(?:\.\d+)*", low):
            out.append(p.upper() if low.startswith("v") else p)
        else:
            out.append(p.capitalize())
    return " ".join(out) if out else model_id


def _discover_live_catalog(agent: CliAgentConfig, resolved: str | None) -> dict[str, Any]:
    """Safely discover real connected providers & models exposed by installed host CLIs (no secrets read)."""
    providers: list[str] = []
    groups: list[dict[str, Any]] = []
    discovered_models: list[str] = []
    host_default = ""
    status_note = ""

    def _add_group(provider_name: str, model_entries: list[dict[str, Any]]) -> None:
        if not model_entries:
            return
        if provider_name not in providers:
            providers.append(provider_name)
        groups.append({"provider": provider_name, "models": model_entries})
        for entry in model_entries:
            mid = entry["id"]
            if mid and mid not in discovered_models:
                discovered_models.append(mid)

    if agent.kind == "opencode" and resolved:
        try:
            proc = subprocess.run(
                _wrap_executable_argv(resolved) + ["models"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=6,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            if proc.returncode == 0 and proc.stdout.strip():
                by_prov: dict[str, list[dict[str, Any]]] = {}
                for line in proc.stdout.splitlines():
                    mid = line.strip()
                    if not mid or " " in mid or mid.startswith(("#", "Warning", "INFO", "ERROR")):
                        continue
                    prov = mid.split("/", 1)[0] if "/" in mid else "opencode"
                    badge = _MODEL_META_HINTS.get(mid, "")
                    if not badge:
                        if "free" in mid.lower():
                            badge = "Free"
                        elif "vision" in mid.lower() or "vl" in mid.lower():
                            badge = "Vision"
                        elif "pro" in mid.lower() or "reasoner" in mid.lower():
                            badge = "Reasoning"
                    by_prov.setdefault(prov, []).append(
                        {"id": mid, "label": _friendly_model_label(mid), "badge": badge, "is_default": False}
                    )
                for prov, items in by_prov.items():
                    _add_group(prov, items)
                if providers:
                    shown = " + ".join(providers[:2])
                    more = f" + {len(providers) - 2} more" if len(providers) > 2 else ""
                    status_note = f"{len(providers)} providers connected · {shown}{more}"
        except Exception:
            pass

    elif agent.kind == "claude":
        settings_file = Path.home() / ".claude" / "settings.json"
        if settings_file.is_file():
            try:
                data = json.loads(settings_file.read_text(encoding="utf-8", errors="replace"))
                if isinstance(data, dict) and isinstance(data.get("model"), str) and data["model"].strip():
                    host_default = data["model"].strip()
                    status_note = f"本机 Claude 配置模型：{host_default}"
            except Exception:
                pass

    elif agent.kind == "codex":
        cfg_file = Path.home() / ".codex" / "config.toml"
        if cfg_file.is_file():
            try:
                raw_toml = cfg_file.read_text(encoding="utf-8", errors="replace")
                m_mod = re.search(r'^\s*model\s*=\s*"([^"]+)"', raw_toml, flags=re.M)
                if m_mod:
                    host_default = m_mod.group(1).strip()
                prov_hits = re.findall(r"^\s*\[model_providers\.([A-Za-z0-9_\-]+)\]", raw_toml, flags=re.M)
                for p in prov_hits:
                    if p not in providers:
                        providers.append(p)
                if host_default:
                    status_note = f"本机 Codex 默认：{host_default}" + (
                        f" · {len(providers)} providers" if providers else ""
                    )
            except Exception:
                pass

    elif agent.kind == "pi" and resolved:
        try:
            proc = subprocess.run(
                _wrap_executable_argv(resolved) + ["--list-models"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=5,
                creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
            )
            combined = (proc.stdout or "") + "\n" + (proc.stderr or "")
            if "No models available" in combined:
                status_note = "未登录提供商 · 请运行 pi /login 或填写独立 API Key"
            else:
                by_prov: dict[str, list[dict[str, Any]]] = {}
                for line in (proc.stdout or "").splitlines():
                    tok = line.strip().split()
                    if not tok or tok[0].lower() in {"provider", "warning:", "no"} or tok[0].startswith("-"):
                        continue
                    mid = tok[0]
                    if "/" in mid:
                        prov = mid.split("/", 1)[0]
                        by_prov.setdefault(prov, []).append(
                            {"id": mid, "label": _friendly_model_label(mid), "badge": "", "is_default": False}
                        )
                for prov, items in by_prov.items():
                    _add_group(prov, items)
                if providers:
                    status_note = f"{len(providers)} providers connected · {' + '.join(providers[:2])}"
        except Exception:
            pass

    # Merge host_default + user configured models cleanly into groups when not already covered
    merged_configured: list[dict[str, Any]] = []
    seen_ids = set(discovered_models)
    if host_default and host_default not in seen_ids:
        seen_ids.add(host_default)
        merged_configured.append(
            {
                "id": host_default,
                "label": host_default,
                "badge": "本机默认",
                "is_default": True,
            }
        )
    for m in [agent.default_model, *(agent.models or [])]:
        clean = (m or "").strip()
        if not clean or clean in seen_ids:
            continue
        seen_ids.add(clean)
        merged_configured.append(
            {
                "id": clean,
                "label": clean,
                "badge": _MODEL_META_HINTS.get(clean, "默认" if clean == agent.default_model else ""),
                "is_default": clean == agent.default_model and not host_default,
            }
        )
    if merged_configured:
        label = agent.name.upper()
        if not groups:
            _add_group(label, merged_configured)
        elif agent.kind != "opencode":
            _add_group(label, merged_configured)

    return {
        "connected_providers": providers,
        "model_groups": groups,
        "discovered_models": discovered_models,
        "host_default_model": host_default,
        "status_note": status_note,
    }


def detect_agent(agent: CliAgentConfig, force_refresh: bool = False) -> dict[str, Any]:
    cache_key = f"{agent.id}:{agent.kind}:{agent.executable}:{','.join(agent.models)}:{agent.default_model}"
    now = time.monotonic()
    if not force_refresh and cache_key in _PROBE_CACHE:
        ts, cached = _PROBE_CACHE[cache_key]
        if now - ts < _PROBE_TTL_SEC:
            merged = {**public_cli_agent(agent), **cached}
            return merged

    resolved = _resolve_binary(agent)
    detected = bool(resolved)
    version = _probe_version(resolved, agent.kind) if resolved else ""
    catalog = _discover_live_catalog(agent, resolved)
    probe_info = {
        "detected": detected,
        "resolved_path": resolved or "",
        "version": version,
        "install_hint": _INSTALL_HINTS.get(agent.kind, ""),
        "model_hints": {m: _MODEL_META_HINTS.get(m, "") for m in agent.models},
        **catalog,
    }
    _PROBE_CACHE[cache_key] = (now, probe_info)
    return {**public_cli_agent(agent), **probe_info}


def list_detected_agents(cfg: AppConfig | None = None, force_refresh: bool = False) -> list[dict[str, Any]]:
    app_cfg = cfg or load_config()
    return [detect_agent(a, force_refresh=force_refresh) for a in app_cfg.cli_agents]


def get_cli_agent(cfg: AppConfig, agent_id: str) -> CliAgentConfig | None:
    for a in cfg.cli_agents:
        if a.id == agent_id:
            return a
    return None


def _snapshot_workspace_files(root: Path) -> dict[str, float]:
    snap: dict[str, float] = {}
    if not root.is_dir():
        return snap
    skip_dirs = {".git", ".probelab", "node_modules", ".venv", "__pycache__", ".pytest_cache"}
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames if d not in skip_dirs]
        for fn in filenames:
            p = Path(dirpath) / fn
            try:
                rel = p.relative_to(root).as_posix()
                snap[rel] = p.stat().st_mtime
            except OSError:
                pass
    return snap


def _collect_new_artifacts(root: Path, before: dict[str, float]) -> list[dict[str, Any]]:
    after = _snapshot_workspace_files(root)
    artifacts: list[dict[str, Any]] = []
    for rel, mtime in sorted(after.items(), key=lambda kv: kv[1], reverse=True):
        prev = before.get(rel)
        if prev is not None and abs(mtime - prev) < 0.05:
            continue
        p = root / rel
        ext = p.suffix.lower()
        if ext not in _ARTIFACT_EXTS and not rel.lower().endswith(".nii.gz"):
            continue
        artifacts.append(
            {
                "path": rel,
                "name": p.name,
                "preview_kind": detect_preview_kind(p),
                "size": p.stat().st_size if p.is_file() else 0,
            }
        )
    return artifacts[:16]


def prepare_bridge_context(
    *,
    cwd: Path,
    api_base: str = "http://127.0.0.1:8765",
    project_id: str = "default",
    conversation_id: str = "",
    privacy_mode: str = "shield",
) -> Path:
    """Write .probelab/bridge.json in workspace so CLI agents can call ProbeLab bridge endpoints."""
    bridge_dir = cwd / ".probelab"
    bridge_dir.mkdir(parents=True, exist_ok=True)
    bridge_file = bridge_dir / "bridge.json"
    payload = {
        "probelab_version": "2.1.0-rc.1",
        "api_base": api_base,
        "project_id": project_id,
        "conversation_id": conversation_id,
        "workspace_cwd": str(cwd),
        "privacy_mode": privacy_mode,
        "endpoints": {
            "context": f"{api_base}/api/bridge/context?project_id={project_id}&conversation_id={conversation_id}",
            "literature_search": f"{api_base}/api/bridge/literature",
            "register_artifact": f"{api_base}/api/bridge/artifacts",
            "privacy_sanitize": f"{api_base}/api/bridge/privacy/sanitize",
        },
        "artifact_preview_hint": (
            "Any scientific figures (.png/.svg/.pdf), 3D structures (.pdb/.cif/.stl), "
            "medical volumes (.nii.gz/.dcm), tables (.csv/.tsv), or manuscripts (.tex/.md/.pptx) "
            "saved inside workspace_cwd are automatically surfaced in ProbeLab's live Split Workbench."
        ),
    }
    bridge_file.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
    return bridge_file


def _build_bridge_prompt_prefix(cwd: Path, bridge_file: Path, api_base: str) -> str:
    return (
        "[ProbeLab CLI Bridge Context]\n"
        f"- Workspace directory: {cwd}\n"
        f"- Bridge descriptor: {bridge_file} (local API: {api_base})\n"
        "- You may freely invoke local scientific/engineering tools installed on this machine "
        "(Python, DFT/VASP/QE/ORCA, GROMACS/LAMMPS, PyMOL, LaTeX, Git, etc.) inside the workspace.\n"
        "- Save generated figures, data tables, structures (.pdb/.cif/.stl/.nii.gz), or reports inside the workspace "
        "so ProbeLab can automatically preview them in its scientific workbench.\n"
        "- For verified academic references without hallucinating DOIs, you may POST JSON "
        f'{"{"}"query": "...", "sources": ["OpenAlex", "arXiv"]{"}"} to {api_base}/api/bridge/literature.\n\n'
    )


def _prepare_env(
    agent: CliAgentConfig,
    *,
    cwd: Path,
    bridge_file: Path,
    api_base: str,
    project_id: str,
    conversation_id: str,
    privacy_mode: str,
) -> dict[str, str]:
    env = os.environ.copy()
    env["PROBELAB_WORKSPACE"] = str(cwd)
    env["PROBELAB_API_URL"] = api_base
    env["PROBELAB_BRIDGE_FILE"] = str(bridge_file)
    env["PROBELAB_PROJECT_ID"] = project_id
    if conversation_id:
        env["PROBELAB_CONVERSATION_ID"] = conversation_id
    env["PROBELAB_PRIVACY_MODE"] = privacy_mode
    env.setdefault("PYTHONIOENCODING", "utf-8")

    # Optional per-agent custom API key & Base URL override (never logged!)
    if agent.api_key.strip():
        key_var = agent.api_key_env.strip() or (
            "ANTHROPIC_API_KEY"
            if agent.kind == "claude"
            else "GEMINI_API_KEY"
            if agent.kind in {"gemini", "agy"}
            else "OPENAI_API_KEY"
        )
        env[key_var] = agent.api_key.strip()
    if agent.base_url.strip():
        url_var = agent.base_url_env.strip() or (
            "ANTHROPIC_BASE_URL" if agent.kind == "claude" else "OPENAI_BASE_URL"
        )
        env[url_var] = agent.base_url.strip()
    for k, v in (agent.extra_env or {}).items():
        if k.strip():
            env[k.strip()] = str(v)
    return env


def _build_command(
    agent: CliAgentConfig,
    resolved: str,
    *,
    prompt: str,
    cwd: Path,
    model: str,
    effort: str,
    permission_mode: str,
    codex_out_file: Path | None = None,
) -> tuple[list[str], bytes | None, str]:
    """Build exact argv + optional stdin payload + safe display preview (never leaks keys)."""
    prefix = _wrap_executable_argv(resolved)
    extra = [str(x) for x in (agent.extra_args or []) if str(x).strip()]
    stdin_bytes: bytes | None = None

    if agent.kind == "claude":
        args = ["-p", "--output-format", "text"]
        if model:
            args += ["--model", model]
        if effort in {"low", "medium", "high", "max"}:
            args += ["--effort", effort]
        if permission_mode == "full_access":
            args.append("--dangerously-skip-permissions")
        elif permission_mode == "ask":
            args += ["--permission-mode", "plan"]
        else:
            args += ["--permission-mode", "acceptEdits"]
        args += extra
        stdin_bytes = prompt.encode("utf-8")
        preview = f"claude {' '.join(args)}"
        return prefix + args, stdin_bytes, preview

    if agent.kind == "codex":
        args = ["exec", "--skip-git-repo-check", "-C", str(cwd)]
        if model:
            args += ["-m", model]
        if effort in {"low", "medium", "high", "max"}:
            args += ["--effort", effort]
        if permission_mode == "full_access":
            args.append("--dangerously-bypass-approvals-and-sandbox")
        elif permission_mode == "ask":
            args += ["-s", "read-only"]
        else:
            args += ["-s", "workspace-write"]
        if codex_out_file is not None:
            args += ["-o", str(codex_out_file)]
        args += extra + ["-"]
        stdin_bytes = prompt.encode("utf-8")
        preview = f"codex {' '.join(args)}"
        return prefix + args, stdin_bytes, preview

    if agent.kind == "agy":
        args = ["--print", "--output-format", "text"]
        if model:
            args += ["--model", model]
        if effort in {"low", "medium", "high", "max"}:
            args += ["--effort", effort]
        if permission_mode == "full_access":
            args.append("--dangerously-skip-permissions")
        elif permission_mode == "ask":
            args += ["--mode", "plan"]
        else:
            args += ["--mode", "accept-edits"]
        args += extra + [prompt]
        preview = f"agy --print --output-format text{' --model ' + model if model else ''} --effort {effort}"
        return prefix + args, None, preview

    if agent.kind == "pi":
        args = ["-p", "--no-session", "--mode", "text"]
        if model:
            args += ["--model", model]
        if effort in {"low", "medium", "high", "max"}:
            args += ["--thinking", effort]
        if agent.api_key.strip():
            args += ["--api-key", agent.api_key.strip()]
        args += extra + ["--", prompt]
        safe_args = [a if i == 0 or args[i - 1] != "--api-key" else "[redacted]" for i, a in enumerate(args[:-1])]
        preview = f"pi {' '.join(safe_args)}"
        return prefix + args, None, preview

    if agent.kind == "opencode":
        args = ["run"]
        if model:
            args += ["-m", model]
        args += extra + [prompt]
        preview = f"opencode run{' -m ' + model if model else ''}"
        return prefix + args, None, preview

    if agent.kind == "gemini":
        args = ["-p", prompt]
        if model:
            args = ["-m", model] + args
        args = extra + args
        preview = f"gemini{' -m ' + model if model else ''} -p <prompt>"
        return prefix + args, None, preview

    # Custom CLI agent
    tpl = (agent.command_template or "").strip()
    if tpl:
        rendered = (
            tpl.replace("{model}", model)
            .replace("{effort}", effort)
            .replace("{cwd}", str(cwd))
        )
        raw_tokens = shlex.split(rendered, posix=(os.name != "nt"))
        clean_tokens = [
            t[1:-1] if len(t) >= 2 and t[0] == t[-1] and t[0] in {'"', "'"} else t
            for t in raw_tokens
        ]
        if "{prompt}" in rendered:
            tokens = [t.replace("{prompt}", prompt) for t in clean_tokens]
        else:
            tokens = clean_tokens
            stdin_bytes = prompt.encode("utf-8")
        preview = f"{Path(resolved).name} {rendered[:120]}"
        return prefix + tokens + extra, stdin_bytes, preview

    stdin_bytes = prompt.encode("utf-8")
    return prefix + extra, stdin_bytes, f"{Path(resolved).name} {' '.join(extra)}"


async def _kill_process_tree(proc: asyncio.subprocess.Process) -> None:
    if proc.returncode is not None:
        return
    try:
        if os.name == "nt" and proc.pid:
            subprocess.run(
                ["taskkill", "/F", "/T", "/PID", str(proc.pid)],
                capture_output=True,
                timeout=5,
                creationflags=subprocess.CREATE_NO_WINDOW,
            )
        else:
            proc.kill()
    except Exception:
        try:
            proc.kill()
        except Exception:
            pass


def _maybe_create_worktree(cwd: Path, run_id: str) -> Path | None:
    """Create an isolated ORCA-style Git worktree if cwd is inside a git repo."""
    try:
        check = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=3,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        if check.returncode != 0:
            return None
        wt_dir = cwd / ".probelab" / "worktrees" / run_id
        wt_dir.parent.mkdir(parents=True, exist_ok=True)
        mk = subprocess.run(
            ["git", "worktree", "add", "--detach", str(wt_dir), "HEAD"],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=10,
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        if mk.returncode == 0 and wt_dir.is_dir():
            return wt_dir
    except Exception:
        pass
    return None


async def run_cli_agent(
    *,
    agent: CliAgentConfig,
    prompt: str,
    cwd: str | Path,
    model_override: str = "",
    effort_override: str = "",
    permission_override: str = "",
    include_bridge: bool = True,
    use_worktree: bool = False,
    project_id: str = "default",
    conversation_id: str = "",
    api_base: str = "http://127.0.0.1:8765",
    privacy: PrivacyConfig | None = None,
    cancel_event: asyncio.Event | None = None,
    on_output: Callable[[str], Awaitable[None]] | None = None,
    timeout_sec: int | None = None,
) -> CliRunResult:
    """Execute a configured external CLI agent asynchronously with Privacy Shield & Bridge."""
    t0 = time.monotonic()
    app_cfg = load_config()
    pcfg = privacy or app_cfg.privacy
    eff_model = (model_override or agent.default_model or "").strip()
    eff_effort = (effort_override or agent.effort or "high").strip()
    eff_perm = (permission_override or agent.permission_mode or "workspace").strip()
    work_dir = Path(cwd).expanduser().resolve()
    work_dir.mkdir(parents=True, exist_ok=True)

    # Enforce Local-Only privacy firewall on non-local CLI agents
    endpoint_is_local = agent.is_local or (bool(agent.base_url.strip()) and is_local_url(agent.base_url))
    if pcfg.mode == "local_only" and not endpoint_is_local:
        record_audit(
            target_host=f"cli:{agent.kind}",
            model=eff_model or agent.name,
            mode=pcfg.mode,
            is_local=False,
            counts={},
            blocked=True,
        )
        raise PrivacyBlockedError(
            f"科研隐私护盾处于「纯本地硬隔离 (Local-Only)」模式，已拦截外部 CLI 智能体「{agent.name}」。"
            "若该 CLI 已指向本机模型，请在「设置 → CLI 智能体」勾选其本地运行选项，或切换隐私模式为「双向可逆脱敏伪装」。"
        )

    resolved = _resolve_binary(agent)
    if not resolved:
        hint = _INSTALL_HINTS.get(agent.kind, "")
        raise FileNotFoundError(
            f"未在本机找到 CLI 智能体「{agent.name}」的可执行程序。"
            + (f" 请先安装（{hint}）或在「设置 → CLI 智能体」中手动指定可执行文件路径。" if hint else "")
        )

    run_id = f"cli_{uuid.uuid4().hex[:8]}"
    worktree_dir: Path | None = _maybe_create_worktree(work_dir, run_id) if use_worktree else None
    exec_cwd = worktree_dir or work_dir

    bridge_file = prepare_bridge_context(
        cwd=exec_cwd,
        api_base=api_base,
        project_id=project_id,
        conversation_id=conversation_id,
        privacy_mode=pcfg.mode,
    )

    # Apply Privacy Shield to user prompt before passing to non-local CLI agent
    p_session = PrivacySession(
        mode=pcfg.mode,
        target_host=f"cli:{agent.kind}",
        is_local=endpoint_is_local,
        restore_enabled=pcfg.restore_in_response,
    )
    sanitized_prompt = p_session.sanitize_text(prompt, pcfg)
    if p_session.total_masked > 0:
        sanitized_prompt += (
            "\n\n[Placeholder Preservation Note: keep tokens like [COMPOUND_1], [TERM_1], [LOCAL_PATH_1] verbatim in your answer.]"
        )
    record_audit(
        target_host=f"cli:{agent.kind}",
        model=eff_model or agent.name,
        mode=pcfg.mode,
        is_local=endpoint_is_local,
        counts=p_session.counts,
        blocked=False,
    )

    full_prompt = (
        _build_bridge_prompt_prefix(exec_cwd, bridge_file, api_base) + sanitized_prompt
        if include_bridge
        else sanitized_prompt
    )

    codex_out_file: Path | None = None
    if agent.kind == "codex":
        codex_out_file = Path(tempfile.gettempdir()) / f"probelab_{run_id}_last.txt"

    argv, stdin_bytes, preview = _build_command(
        agent,
        resolved,
        prompt=full_prompt,
        cwd=exec_cwd,
        model=eff_model,
        effort=eff_effort,
        permission_mode=eff_perm,
        codex_out_file=codex_out_file,
    )
    env = _prepare_env(
        agent,
        cwd=exec_cwd,
        bridge_file=bridge_file,
        api_base=api_base,
        project_id=project_id,
        conversation_id=conversation_id,
        privacy_mode=pcfg.mode,
    )

    before_files = _snapshot_workspace_files(exec_cwd)
    limit = timeout_sec or agent.timeout_sec or 600
    stdout_chunks: list[str] = []
    stderr_chunks: list[str] = []
    restorer = StreamingRestorer(p_session)

    proc = await asyncio.create_subprocess_exec(
        *argv,
        stdin=asyncio.subprocess.PIPE if stdin_bytes is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=str(exec_cwd),
        env=env,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
    )

    if stdin_bytes is not None and proc.stdin is not None:
        try:
            proc.stdin.write(stdin_bytes)
            await proc.stdin.drain()
            proc.stdin.close()
        except Exception:
            pass

    async def _pump_stdout() -> None:
        assert proc.stdout is not None
        while True:
            chunk = await proc.stdout.read(1024)
            if not chunk:
                break
            decoded = chunk.decode("utf-8", errors="replace")
            stdout_chunks.append(decoded)
            if on_output:
                restored = restorer.feed(decoded)
                if restored:
                    await on_output(restored)

    async def _pump_stderr() -> None:
        assert proc.stderr is not None
        while True:
            chunk = await proc.stderr.read(1024)
            if not chunk:
                break
            stderr_chunks.append(chunk.decode("utf-8", errors="replace"))

    async def _watch_cancel() -> None:
        if not cancel_event:
            return
        await cancel_event.wait()
        await _kill_process_tree(proc)

    stdout_task = asyncio.create_task(_pump_stdout())
    stderr_task = asyncio.create_task(_pump_stderr())
    cancel_task = asyncio.create_task(_watch_cancel()) if cancel_event else None

    timed_out = False
    try:
        await asyncio.wait_for(asyncio.gather(stdout_task, stderr_task, proc.wait()), timeout=limit)
    except asyncio.TimeoutError:
        timed_out = True
        await _kill_process_tree(proc)
        for t in (stdout_task, stderr_task):
            t.cancel()
    finally:
        if cancel_task:
            cancel_task.cancel()

    tail = restorer.flush()
    if tail and on_output:
        await on_output(tail)

    raw_stdout = "".join(stdout_chunks).strip()
    raw_stderr = "".join(stderr_chunks).strip()
    # Redact any configured API key from stderr/stdout defensively
    if agent.api_key.strip():
        raw_stdout = raw_stdout.replace(agent.api_key.strip(), "[redacted]")
        raw_stderr = raw_stderr.replace(agent.api_key.strip(), "[redacted]")

    final_text = raw_stdout
    if codex_out_file is not None and codex_out_file.is_file():
        try:
            last_msg = codex_out_file.read_text(encoding="utf-8", errors="replace").strip()
            if last_msg:
                final_text = last_msg
        except OSError:
            pass
        finally:
            codex_out_file.unlink(missing_ok=True)

    final_text = p_session.restore_text(final_text)
    restored_stdout = p_session.restore_text(raw_stdout)
    exit_code = proc.returncode if proc.returncode is not None else -1
    artifacts = _collect_new_artifacts(exec_cwd, before_files)
    elapsed_ms = int((time.monotonic() - t0) * 1000)

    err_msg = ""
    if timed_out:
        err_msg = f"CLI 智能体「{agent.name}」执行超过 {limit} 秒已自动终止。"
    elif cancel_event and cancel_event.is_set():
        err_msg = "CLI 智能体任务已由用户手动停止。"
    elif exit_code != 0 and not final_text:
        err_msg = raw_stderr[:500] or f"CLI 智能体退出码为 {exit_code}。"

    return CliRunResult(
        agent_id=agent.id,
        agent_name=agent.name,
        kind=agent.kind,
        model=eff_model,
        effort=eff_effort,
        permission_mode=eff_perm,
        cwd=str(exec_cwd),
        text=final_text,
        stdout=restored_stdout,
        stderr=raw_stderr[:2000],
        exit_code=exit_code,
        elapsed_ms=elapsed_ms,
        command_preview=preview,
        artifacts=artifacts,
        privacy_report=p_session.report(),
        worktree_path=str(worktree_dir) if worktree_dir else "",
        error=err_msg,
    )
