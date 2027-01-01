"""Round 6B: Redacted diagnostics bundle export and strict offline-by-default version check."""
from __future__ import annotations

import datetime
import getpass
import importlib.metadata
import io
import ipaddress
import json
import os
import platform
import re
import socket
import sys
import urllib.request
import zipfile
from pathlib import Path
from typing import Any
from urllib.parse import urljoin, urlparse

from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response

from .. import config, storage
from . import privacy

router = APIRouter(tags=["diagnostics"])

APP_VERSION = "1.1.0"

_KEY_PACKAGES: tuple[str, ...] = (
    "fastapi",
    "pydantic",
    "numpy",
    "httpx",
    "uvicorn",
    "pypdf",
    "python-docx",
    "python-pptx",
    "Pillow",
    "defusedxml",
    "pydicom",
    "nibabel",
)

_CORE_DB_TABLES: tuple[str, ...] = (
    "projects",
    "conversations",
    "messages",
    "project_papers",
    "paper_chunks",
    "literature_matrices",
    "research_hypotheses",
    "precedent_checks",
    "knowledge_cards",
    "replication_runs",
    "paper_projects",
    "paper_figures",
    "project_pipelines",
    "research_boards",
    "board_cards",
    "research_missions",
    "mission_sprints",
)

_SK_SECRET_RE = re.compile(r"\bsk-[A-Za-z0-9_\-]{6,}\b")
_VENDOR_KEY_RE = re.compile(
    r"\b(?:"
    r"AIza[0-9A-Za-z_\-]{20,}|"
    r"ghp_[0-9A-Za-z]{12,}|"
    r"gho_[0-9A-Za-z]{12,}|"
    r"github_pat_[0-9A-Za-z_]{16,}|"
    r"AKIA[0-9A-Z]{12,}|"
    r"hf_[0-9A-Za-z]{12,}|"
    r"pplx-[0-9A-Za-z]{12,}|"
    r"xox[baprs]-[0-9A-Za-z\-]{10,}"
    r")\b"
)
_AUTH_DIGEST_RE = re.compile(
    r'(?i)(\bAuthorization\s*[:=]\s*Digest\s+)(?:[A-Za-z0-9_\-]+\s*=\s*(?:"[^"]*"|[^\s,;]+)(?:\s*,\s*)?)+'
)
_AUTH_SCHEME_RE = re.compile(
    r"(?i)(\bAuthorization\s*[:=]\s*(?:Basic|Bearer|Token|Api[-_]?Key)\s+)([^\s\"',;{}]{4,})"
)
_BEARER_RE = re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-+/=]{6,}\b")
_URL_BASIC_AUTH_RE = re.compile(
    r"([a-zA-Z][a-zA-Z0-9+.\-]*://)([^/\s:@\"']+):([^/\s@\"']+)@"
)
_URL_QUERY_SECRET_RE = re.compile(
    r"(?i)([?&](?:api[_-]?key|access[_-]?token|refresh[_-]?token|id[_-]?token|token|secret|password|passwd|key)=)([^&#\s\"'<>]+)"
)
_KV_SECRET_RE = re.compile(
    r'(?i)("?(?:api[_-]?key|authorization|secret|token|password)"?\s*[:=]\s*"?)(?!\[REDACTED)(?!(?:Basic|Bearer|Token|Digest|Api[-_]?Key)\s+\[REDACTED)([^"\s,;<>&#]{4,})("?)'
)
_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_IPV4_RE = re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b")
_WIN_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_])[A-Za-z]:\\(?:"
    r"(?:[^\\/:*?\"<>|\r\n\s]+(?: [^\s\\/:*?\"<>|\r\n@=,;\"'()\[\]]+){0,3}\\)+"
    r"(?:[^\\/:*?\"<>|\r\n\s.@=,;\"'()\[\]]+(?: [^\s\\/:*?\"<>|\r\n.@=,;\"'()\[\]]+){0,3}(?:\.[A-Za-z0-9]{1,8}){1,2}|[^\\/:*?\"<>|\r\n\s\"'()\[\],;]*)"
    r"|[^\\/:*?\"<>|\r\n\s\"'()\[\],;]+"
    r")"
)
_WIN_POSIX_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_])[A-Za-z]:/(?:"
    r"(?:[^/:*?\"<>|\r\n\s]+(?: [^\s/:*?\"<>|\r\n@=,;\"'()\[\]]+){0,3}/)+"
    r"(?:[^/:*?\"<>|\r\n\s.@=,;\"'()\[\]]+(?: [^\s/:*?\"<>|\r\n.@=,;\"'()\[\]]+){0,3}(?:\.[A-Za-z0-9]{1,8}){1,2}|[^/:*?\"<>|\r\n\s\"'()\[\],;]*)"
    r"|[^/:*?\"<>|\r\n\s\"'()\[\],;]+"
    r")"
)
_POSIX_SENSITIVE_PATH_RE = re.compile(
    r"(?:^|(?<=[\s(\"'`=,:]))(/(?:Users|home|mnt|data|var|opt|srv|Volumes|tmp|private)/"
    r"(?:(?:[^/:*?\"<>|\r\n\s]+(?: [^\s/:*?\"<>|\r\n@=,;\"'()\[\]]+){0,3}/)+"
    r"(?:[^/:*?\"<>|\r\n\s.@=,;\"'()\[\]]+(?: [^\s/:*?\"<>|\r\n.@=,;\"'()\[\]]+){0,3}(?:\.[A-Za-z0-9]{1,8}){1,2}|[^/:*?\"<>|\r\n\s\"'()\[\],;]*)"
    r"|[^/:*?\"<>|\r\n\s\"'()\[\],;]+))"
)
_SEMVER_RE = re.compile(
    r"^v?(?P<major>0|[1-9]\d*)\.(?P<minor>0|[1-9]\d*)\.(?P<patch>0|[1-9]\d*)(?:-(?P<pre>[0-9A-Za-z.\-]+))?(?:\+[0-9A-Za-z.\-]+)?$"
)


def _resolve_data_dir() -> Path:
    env_dir = (os.environ.get("PROBELAB_DATA_DIR") or "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    rt = Path(config.RUNTIME_DIR).resolve()
    if rt.name == "runtime":
        return rt.parent
    return Path(config.DATA_ROOT).resolve()


def _host_usernames() -> list[str]:
    names: set[str] = set()
    for getter in (
        lambda: getpass.getuser(),
        lambda: os.environ.get("USERNAME", ""),
        lambda: os.environ.get("USER", ""),
        lambda: Path.home().name,
    ):
        try:
            val = (getter() or "").strip()
            if len(val) >= 2:
                names.add(val)
        except Exception:
            continue
    return sorted(names, key=len, reverse=True)


def _collect_known_secrets(cfg: config.AppConfig) -> list[str]:
    secrets_list: list[str] = []
    for candidate in (
        cfg.chat.api_key,
        cfg.image.api_key,
        *(mp.api_key for mp in cfg.model_pool),
        *(ag.api_key for ag in cfg.cli_agents),
    ):
        val = (candidate or "").strip()
        if len(val) >= 6:
            secrets_list.append(val)
    return sorted(set(secrets_list), key=len, reverse=True)


def redact_diagnostic_text(text: str, cfg: config.AppConfig | None = None) -> str:
    """Strictly strip API keys, Bearer tokens, PII, host paths/usernames, and custom terms."""
    if not text:
        return ""
    active_cfg = cfg or config.load_config()
    out = str(text)

    # 1. Exact known configured secrets
    for secret_val in _collect_known_secrets(active_cfg):
        out = out.replace(secret_val, "[REDACTED_SECRET]")

    # 2. Custom privacy terms (always enforced in diagnostics regardless of privacy.mode)
    custom_terms = sorted(
        (r.term.strip() for r in active_cfg.privacy.custom_terms if (r.term or "").strip()),
        key=len,
        reverse=True,
    )
    for term in custom_terms:
        flags = re.IGNORECASE if term.isascii() else 0
        out = re.sub(re.escape(term), "[REDACTED_TERM]", out, flags=flags)

    # 3. API keys, vendor keys, Authorization headers, URL Basic-Auth & query secrets, key=value secrets
    out = _URL_BASIC_AUTH_RE.sub(r"\1[REDACTED_USER]:[REDACTED_PASS]@", out)
    out = _URL_QUERY_SECRET_RE.sub(r"\1[REDACTED]", out)
    out = _AUTH_DIGEST_RE.sub(r"\1[REDACTED_CREDENTIALS]", out)
    out = _AUTH_SCHEME_RE.sub(r"\1[REDACTED_TOKEN]", out)
    out = _SK_SECRET_RE.sub("[REDACTED_API_KEY]", out)
    out = _VENDOR_KEY_RE.sub("[REDACTED_API_KEY]", out)
    out = _BEARER_RE.sub("Bearer [REDACTED_TOKEN]", out)
    out = _KV_SECRET_RE.sub(r"\1[REDACTED]\3", out)

    # 4. Run privacy.py PrivacySession in forced shield mode (covers PII, paths, bioseq, custom terms)
    forced_privacy = active_cfg.privacy.model_copy(
        update={
            "mode": "shield",
            "mask_file_paths": True,
            "mask_pii": True,
            "mask_custom_terms": True,
        }
    )
    session = privacy.PrivacySession(
        mode="shield",
        target_host="diagnostics",
        is_local=False,
        restore_enabled=False,
    )
    out = session.sanitize_text(out, forced_privacy)

    # 5. Additional path, IP, email, and host username scrubbing
    out = _WIN_PATH_RE.sub("[REDACTED_PATH]", out)
    out = _WIN_POSIX_PATH_RE.sub("[REDACTED_PATH]", out)
    out = _POSIX_SENSITIVE_PATH_RE.sub("[REDACTED_PATH]", out)
    out = _EMAIL_RE.sub("[REDACTED_EMAIL]", out)
    out = _IPV4_RE.sub(
        lambda m: m.group(0) if m.group(0).startswith(("127.", "0.")) else "[REDACTED_IP]",
        out,
    )
    for uname in _host_usernames():
        out = re.sub(rf"(?<![A-Za-z0-9_]){re.escape(uname)}(?![A-Za-z0-9_])", "[REDACTED_USER]", out, flags=re.IGNORECASE)

    return out


def _safe_url_host(url: str) -> str:
    try:
        parsed = urlparse(url if "://" in (url or "") else f"https://{url}")
        scheme = parsed.scheme or "https"
        host = parsed.hostname or ""
        port = f":{parsed.port}" if parsed.port else ""
        return f"{scheme}://{host}{port}" if host else ""
    except Exception:
        return ""


def _build_system_info() -> dict[str, Any]:
    packages: dict[str, str] = {}
    for pkg in _KEY_PACKAGES:
        try:
            packages[pkg] = importlib.metadata.version(pkg)
        except importlib.metadata.PackageNotFoundError:
            continue
        except Exception:
            continue
    return {
        "app": "ProbeLab",
        "app_version": APP_VERSION,
        "generated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "os": f"{platform.system()} {platform.release()}",
        "arch": platform.machine(),
        "python_version": sys.version.split()[0],
        "frozen": bool(config.IS_FROZEN),
        "cpu_count": os.cpu_count() or 1,
        "data_root_fingerprint": config.data_root_fingerprint(_resolve_data_dir()),
        "packages": packages,
    }


def _build_redacted_config(cfg: config.AppConfig) -> dict[str, Any]:
    return {
        "chat": {
            "provider_type": cfg.chat.provider_type,
            "base_url_host": _safe_url_host(cfg.chat.base_url),
            "model": cfg.chat.model,
            "context_window": cfg.chat.context_window,
            "temperature": cfg.chat.temperature,
            "max_turns": cfg.chat.max_turns,
            "has_api_key": bool(cfg.chat.api_key.strip()),
        },
        "image": {
            "use_chat_credentials": cfg.image.use_chat_credentials,
            "base_url_host": _safe_url_host(cfg.image.base_url),
            "model": cfg.image.model,
            "default_size": cfg.image.default_size,
            "default_count": cfg.image.default_count,
            "has_api_key": bool(
                (cfg.chat.api_key if cfg.image.use_chat_credentials else cfg.image.api_key).strip()
            ),
        },
        "model_pool": [
            {
                "id": mp.id,
                "vendor": mp.vendor,
                "provider_type": mp.provider_type,
                "base_url_host": _safe_url_host(mp.base_url),
                "model": mp.model,
                "enabled": mp.enabled,
                "is_local": mp.is_local,
                "has_api_key": bool(mp.api_key.strip()) or mp.is_local,
            }
            for mp in cfg.model_pool
        ],
        "cli_agents": [
            {
                "id": ag.id,
                "kind": ag.kind,
                "enabled": ag.enabled,
                "default_model": ag.default_model,
                "permission_mode": ag.permission_mode,
                "effort": ag.effort,
                "is_local": ag.is_local,
                "has_api_key": bool(ag.api_key.strip()),
                "has_executable": bool(ag.executable.strip()),
            }
            for ag in cfg.cli_agents
        ],
        "tool_model": cfg.tool_model.model_dump(),
        "privacy": {
            "mode": cfg.privacy.mode,
            "send_no_train_headers": cfg.privacy.send_no_train_headers,
            "mask_file_paths": cfg.privacy.mask_file_paths,
            "mask_pii": cfg.privacy.mask_pii,
            "mask_bio_sequences": cfg.privacy.mask_bio_sequences,
            "mask_smiles": cfg.privacy.mask_smiles,
            "mask_custom_terms": cfg.privacy.mask_custom_terms,
            "obfuscate_numbers": cfg.privacy.obfuscate_numbers,
            "restore_in_response": cfg.privacy.restore_in_response,
            "custom_terms_count": len(cfg.privacy.custom_terms),
        },
        "theme": cfg.theme,
        "locale": cfg.locale,
        "extra_skill_dirs_count": len(cfg.extra_skill_dirs),
        "disabled_skills_count": len(cfg.disabled_skills),
    }


def _build_db_summary() -> dict[str, Any]:
    storage.init_db()
    with storage.get_conn() as conn:
        integrity_rows = conn.execute("PRAGMA integrity_check").fetchall()
        integrity_vals = [str(r[0]) for r in integrity_rows]
        existing = {
            str(r["name"])
            for r in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()
        }
        table_counts: dict[str, int] = {}
        for tbl in _CORE_DB_TABLES:
            if tbl in existing:
                cnt = conn.execute(f"SELECT COUNT(*) FROM {tbl}").fetchone()[0]
                table_counts[tbl] = int(cnt)
    return {
        "integrity_ok": integrity_vals == ["ok"],
        "integrity_check": integrity_vals[0] if len(integrity_vals) == 1 else integrity_vals,
        "schema_table_count": len(existing),
        "table_row_counts": table_counts,
    }


def _collect_redacted_logs(cfg: config.AppConfig, max_lines_per_file: int = 200, max_total_chars: int = 120_000) -> str:
    runtime_dir = Path(config.RUNTIME_DIR).resolve()
    data_dir = _resolve_data_dir()
    candidate_dirs: list[Path] = [
        runtime_dir,
        runtime_dir / "logs",
        data_dir / "logs",
        data_dir / "desktop-logs",
        data_dir,
    ]
    env_log_dir = (os.environ.get("PROBELAB_LOG_DIR") or "").strip()
    if env_log_dir:
        candidate_dirs.insert(0, Path(env_log_dir).expanduser().resolve())

    log_files: list[Path] = []
    seen: set[Path] = set()
    for d in candidate_dirs:
        if not d.is_dir():
            continue
        for pattern in ("*.log", "*.log.*"):
            for fp in sorted(d.glob(pattern)):
                if fp.is_file() and not fp.is_symlink():
                    resolved = fp.resolve()
                    if resolved not in seen:
                        seen.add(resolved)
                        log_files.append(resolved)

    if not log_files:
        return "No local runtime log files found.\n"

    chunks: list[str] = []
    total_chars = 0
    for fp in log_files[:8]:
        try:
            raw_text = fp.read_text(encoding="utf-8", errors="replace")
        except Exception:
            continue
        lines = raw_text.splitlines()[-max_lines_per_file:]
        redacted_lines = [redact_diagnostic_text(line, cfg) for line in lines]
        block = f"=== {fp.name} (tail {len(redacted_lines)} lines) ===\n" + "\n".join(redacted_lines) + "\n"
        if total_chars + len(block) > max_total_chars:
            remaining = max(0, max_total_chars - total_chars)
            if remaining > 0:
                chunks.append(block[:remaining] + "\n[truncated]\n")
            break
        chunks.append(block)
        total_chars += len(block)

    return "\n".join(chunks) if chunks else "No readable runtime log files found.\n"


def _redact_obj(value: Any, cfg: config.AppConfig) -> Any:
    if isinstance(value, str):
        return redact_diagnostic_text(value, cfg)
    if isinstance(value, list):
        return [_redact_obj(v, cfg) for v in value]
    if isinstance(value, dict):
        return {str(k): _redact_obj(v, cfg) for k, v in value.items()}
    return value


def build_diagnostics_bundle_bytes() -> tuple[bytes, str]:
    """Generate a fully redacted diagnostics ZIP bundle."""
    cfg = config.load_config()
    system_info = _redact_obj(_build_system_info(), cfg)
    config_redacted = _redact_obj(_build_redacted_config(cfg), cfg)
    db_summary = _build_db_summary()
    logs_redacted = _collect_redacted_logs(cfg)

    system_json = json.dumps(system_info, ensure_ascii=False, indent=2)
    config_json = json.dumps(config_redacted, ensure_ascii=False, indent=2)
    db_json = json.dumps(db_summary, ensure_ascii=False, indent=2)

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        zf.writestr("system_info.json", system_json.encode("utf-8"))
        zf.writestr("config_redacted.json", config_json.encode("utf-8"))
        zf.writestr("db_summary.json", db_json.encode("utf-8"))
        zf.writestr("recent_logs_redacted.txt", logs_redacted.encode("utf-8"))

    ts = datetime.datetime.now(datetime.timezone.utc).strftime("%Y%m%d-%H%M%S")
    return buf.getvalue(), f"probelab-diagnostics-{ts}.zip"


def parse_semver(version: str) -> tuple[int, int, int, int, tuple[Any, ...]]:
    """Parse semver into a comparable tuple where final releases outrank prereleases."""
    raw = str(version or "").strip()
    m = _SEMVER_RE.fullmatch(raw)
    if not m:
        raise ValueError(f"无效的语义化版本号：{version!r}")
    major = int(m.group("major"))
    minor = int(m.group("minor"))
    patch = int(m.group("patch"))
    pre = m.group("pre")
    if not pre:
        return (major, minor, patch, 1, ())
    parts: list[tuple[int, Any]] = []
    for token in pre.split("."):
        if token.isdigit():
            parts.append((0, int(token)))
        else:
            parts.append((1, token))
    return (major, minor, patch, 0, tuple(parts))


def _validate_https_url(url: str) -> str:
    cleaned = str(url or "").strip()
    if not cleaned:
        return ""
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() != "https" or not parsed.hostname:
        raise ValueError(f"不安全的下载链接（仅允许 https:// 协议）：{cleaned}")
    return cleaned


def evaluate_update_manifest(current_version: str, manifest: dict[str, Any]) -> dict[str, Any]:
    """Pure offline evaluator comparing current semver against an update manifest dict."""
    if not isinstance(manifest, dict):
        raise ValueError("更新清单格式无效：必须为 JSON 对象。")
    latest = str(manifest.get("latest_version") or manifest.get("version") or "").strip()
    if not latest:
        raise ValueError("更新清单缺少 latest_version 字段。")

    cur_tuple = parse_semver(current_version)
    lat_tuple = parse_semver(latest)

    download_url = _validate_https_url(str(manifest.get("download_url") or ""))
    release_notes = str(manifest.get("release_notes") or "").strip()
    sha256_val = str(manifest.get("sha256") or "").strip().lower()
    if sha256_val and not re.fullmatch(r"[0-9a-f]{64}", sha256_val):
        raise ValueError("更新清单中的 sha256 校验和格式无效（须为 64 位十六进制字符串）。")

    is_newer = lat_tuple > cur_tuple
    return {
        "status": "update_available" if is_newer else "up_to_date",
        "current_version": str(current_version).strip().lstrip("v"),
        "latest_version": latest.lstrip("v"),
        "update_available": is_newer,
        "release_notes": release_notes,
        "download_url": download_url,
        "sha256": sha256_val,
    }


def _is_forbidden_ssrf_host(host: str) -> bool:
    h = (host or "").strip().lower().rstrip(".")
    if not h:
        return True
    if h in {"localhost", "localhost.localdomain", "ip6-localhost", "ip6-loopback"} or h.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(h)
        return (
            ip.is_loopback
            or ip.is_private
            or ip.is_link_local
            or ip.is_multicast
            or ip.is_reserved
            or ip.is_unspecified
        )
    except ValueError:
        pass
    try:
        infos = socket.getaddrinfo(h, None, proto=socket.IPPROTO_TCP)
        for info in infos:
            addr = info[4][0]
            try:
                ip = ipaddress.ip_address(addr.split("%", 1)[0])
                if (
                    ip.is_loopback
                    or ip.is_private
                    or ip.is_link_local
                    or ip.is_multicast
                    or ip.is_reserved
                    or ip.is_unspecified
                ):
                    return True
            except ValueError:
                continue
    except OSError:
        # DNS resolution may be unavailable in pure offline unit tests for public domains;
        # real connections will still fail cleanly in urllib.
        return False
    return False


def _validate_public_https_url(url: str) -> str:
    safe = _validate_https_url(url)
    if not safe:
        return ""
    parsed = urlparse(safe)
    host = parsed.hostname or ""
    if _is_forbidden_ssrf_host(host):
        raise ValueError(f"不安全的目标地址（禁止访问回环或私网主机）：{host}")
    return safe


class _SafeHTTPSRedirectHandler(urllib.request.HTTPRedirectHandler):
    """Block HTTP protocol downgrades and redirects to loopback/private IP targets (SSRF)."""

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urljoin(req.full_url, newurl)
        _validate_public_https_url(target)
        return super().redirect_request(req, fp, code, msg, headers, target)


def check_system_version(*, allow_network: bool = False, current_version: str = APP_VERSION) -> dict[str, Any]:
    """Offline-by-default version check. Never performs network calls unless explicitly permitted."""
    cfg = config.load_config()
    local_only = cfg.privacy.mode == "local_only"

    if not allow_network:
        return {
            "status": "offline_skipped",
            "current_version": current_version,
            "latest_version": current_version,
            "update_available": False,
            "network_used": False,
            "reason": "默认严格离线检测（allow_network=false），未发起任何外部网络请求。",
        }

    if local_only:
        return {
            "status": "offline_skipped",
            "current_version": current_version,
            "latest_version": current_version,
            "update_available": False,
            "network_used": False,
            "reason": "隐私护盾处于纯本地硬隔离模式（local_only），已拦截外部版本检测请求。",
        }

    manifest_url = (os.environ.get("PROBELAB_UPDATE_MANIFEST_URL") or "").strip()
    if not manifest_url:
        return {
            "status": "offline_skipped",
            "current_version": current_version,
            "latest_version": current_version,
            "update_available": False,
            "network_used": False,
            "reason": "未配置更新清单地址（PROBELAB_UPDATE_MANIFEST_URL），跳过联网检测。",
        }

    try:
        safe_url = _validate_public_https_url(manifest_url)
    except ValueError as exc:
        return {
            "status": "offline_skipped",
            "current_version": current_version,
            "latest_version": current_version,
            "update_available": False,
            "network_used": False,
            "reason": str(exc),
        }

    req = urllib.request.Request(
        safe_url,
        headers={"Accept": "application/json", "User-Agent": f"ProbeLab/{current_version}"},
        method="GET",
    )
    opener = urllib.request.build_opener(_SafeHTTPSRedirectHandler())
    with opener.open(req, timeout=5.0) as resp:
        raw = resp.read(256 * 1024)
    manifest = json.loads(raw.decode("utf-8"))
    result = evaluate_update_manifest(current_version, manifest)
    result["network_used"] = True
    return result


@router.get("/api/diagnostics/bundle")
def api_diagnostics_bundle() -> Response:
    try:
        zip_bytes, filename = build_diagnostics_bundle_bytes()
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"生成诊断包失败：{exc}") from exc
    return Response(
        content=zip_bytes,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )


@router.get("/api/system/version-check")
def api_system_version_check(allow_network: bool = Query(default=False)) -> dict[str, Any]:
    try:
        return check_system_version(allow_network=allow_network)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"版本检测请求失败：{exc}") from exc
