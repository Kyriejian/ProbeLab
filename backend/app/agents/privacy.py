"""ProbeLab Research Data Privacy Shield: bidirectional reversible anonymization,
local-only hard firewall, zero-training headers, and local-only audit telemetry."""
from __future__ import annotations

import ipaddress
import re
import time
from collections import deque
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlparse

from ..config import PrivacyConfig, PrivacyTermRule

_AUDIT_LOCK_LOG: deque[dict[str, Any]] = deque(maxlen=40)

_CATEGORY_PREFIX: dict[str, str] = {
    "compound": "COMPOUND",
    "project": "PROJECT",
    "method": "METHOD",
    "entity": "ENTITY",
    "custom": "TERM",
}

_EMAIL_RE = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_IPV4_RE = re.compile(r"\b(?:(?:25[0-5]|2[0-4]\d|1?\d?\d)\.){3}(?:25[0-5]|2[0-4]\d|1?\d?\d)\b")
_CN_PHONE_RE = re.compile(r"(?<!\d)1[3-9]\d{9}(?!\d)")
_WIN_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_])[A-Za-z]:[\\/](?:"
    r"(?:[^\\/:*?\"<>|\r\n\s]+(?: [^\s\\/:*?\"<>|\r\n@=,;\"'()\[\]]+){0,3}[\\/])+"
    r"(?:[^\\/:*?\"<>|\r\n\s.@=,;\"'()\[\]]+(?: [^\s\\/:*?\"<>|\r\n.@=,;\"'()\[\]]+){0,3}(?:\.[A-Za-z0-9]{1,8}){1,2}|[^\\/:*?\"<>|\r\n\s\"'()\[\],;]*)"
    r"|[^\\/:*?\"<>|\r\n\s\"'()\[\],;]+"
    r")"
)
_POSIX_PATH_RE = re.compile(
    r"(?:^|(?<=[\s(\"'`=,:]))(/(?:Users|home|mnt|data|var|opt|srv|Volumes)/"
    r"(?:(?:[^/:*?\"<>|\r\n\s]+(?: [^\s/:*?\"<>|\r\n@=,;\"'()\[\]]+){0,3}/)+"
    r"(?:[^/:*?\"<>|\r\n\s.@=,;\"'()\[\]]+(?: [^\s/:*?\"<>|\r\n.@=,;\"'()\[\]]+){0,3}(?:\.[A-Za-z0-9]{1,8}){1,2}|[^/:*?\"<>|\r\n\s\"'()\[\],;]*)"
    r"|[^/:*?\"<>|\r\n\s\"'()\[\],;]+))"
)
_BIOSEQ_RE = re.compile(r"\b[ACDEFGHIKLMNPQRSTVWYU]{24,}\b")
_SMILES_RE = re.compile(r"(?<![A-Za-z0-9_])(?:[A-Z][a-z]?(?:\d|\(|\)|=|#|\[[^\]]+\])+[^\s,;\"'`]{5,})(?![A-Za-z0-9_])")
_PRECISE_NUM_RE = re.compile(r"(?<![A-Za-z0-9_.\-/])\d+\.\d{3,}(?![A-Za-z0-9_.])")


class PrivacyBlockedError(ValueError):
    """Raised when local-only privacy firewall blocks an outbound cloud model request."""


def is_local_url(url: str) -> bool:
    """Return True if URL points to loopback or private LAN host (safe for local-only mode)."""
    try:
        parsed = urlparse(url if "://" in (url or "") else f"http://{url}")
        host = (parsed.hostname or "").strip().lower()
    except Exception:
        return False
    if not host:
        return False
    if host in {"localhost", "localhost.localdomain"} or host.endswith(".local"):
        return True
    try:
        ip = ipaddress.ip_address(host)
        return ip.is_loopback or ip.is_private or ip.is_link_local
    except ValueError:
        return False


def check_endpoint_allowed(base_url: str, privacy: PrivacyConfig, model_name: str = "") -> None:
    """Enforce strict local-only firewall before any outbound model request."""
    if privacy.mode == "local_only" and not is_local_url(base_url):
        host = urlparse(base_url).hostname or base_url
        record_audit(
            target_host=host,
            model=model_name,
            mode=privacy.mode,
            is_local=False,
            counts={},
            blocked=True,
        )
        raise PrivacyBlockedError(
            f"科研隐私护盾处于「纯本地硬隔离 (Local-Only)」模式，已拦截发往外部云端地址 `{host}` 的请求。"
            "请切换至本机 Ollama / vLLM 等本地模型，或在「设置 → 数据隐私护盾」中调整为「双向可逆脱敏伪装」模式。"
        )


def extra_privacy_headers(privacy: PrivacyConfig) -> dict[str, str]:
    if privacy.mode == "off" or not privacy.send_no_train_headers:
        return {}
    return {
        "X-No-Train": "1",
        "X-Data-Usage-Opt-Out": "true",
        "DNT": "1",
    }


def is_official_openai_host(base_url: str) -> bool:
    try:
        host = (urlparse(base_url).hostname or "").lower()
        return host == "api.openai.com" or host.endswith(".openai.com")
    except Exception:
        return False


@dataclass
class PrivacySession:
    mode: str
    target_host: str
    is_local: bool
    restore_enabled: bool = True
    forward_map: dict[str, str] = field(default_factory=dict)
    reverse_map: dict[str, str] = field(default_factory=dict)
    counts: dict[str, int] = field(default_factory=dict)
    _seq: dict[str, int] = field(default_factory=dict)

    @property
    def total_masked(self) -> int:
        return sum(self.counts.values())

    def token_for(self, original: str, category: str, custom_alias: str = "") -> str:
        key = original
        if key in self.forward_map:
            return self.forward_map[key]
        if custom_alias.strip():
            placeholder = custom_alias.strip()
            # Ensure reverse uniqueness
            if placeholder in self.reverse_map and self.reverse_map[placeholder] != key:
                n = self._seq.get(category, 0) + 1
                self._seq[category] = n
                placeholder = f"{placeholder}_{n}"
        else:
            n = self._seq.get(category, 0) + 1
            self._seq[category] = n
            placeholder = f"[{category}_{n}]"
        self.forward_map[key] = placeholder
        self.reverse_map[placeholder] = key
        self.counts[category] = self.counts.get(category, 0) + 1
        return placeholder

    def sanitize_text(self, text: str, privacy: PrivacyConfig) -> str:
        if not text or self.mode != "shield" or self.is_local:
            return text
        out = text

        # 1. User-defined confidential scientific terms (longest first to avoid partial overlap)
        if privacy.mask_custom_terms and privacy.custom_terms:
            rules: list[PrivacyTermRule] = sorted(
                (r for r in privacy.custom_terms if (r.term or "").strip()),
                key=lambda r: len(r.term.strip()),
                reverse=True,
            )
            for rule in rules:
                raw_term = rule.term.strip()
                prefix = _CATEGORY_PREFIX.get(rule.category, "TERM")
                pattern = re.compile(re.escape(raw_term), flags=re.IGNORECASE if raw_term.isascii() else 0)

                def _repl_term(m: re.Match[str], _pref: str = prefix, _alias: str = rule.alias) -> str:
                    matched = m.group(0)
                    return self.token_for(matched, _pref, _alias)

                out = pattern.sub(_repl_term, out)

        # 2. Local file paths (preserve harmless extension like .csv/.pdb when present)
        if privacy.mask_file_paths:
            def _repl_path(m: re.Match[str]) -> str:
                raw = m.group(0)
                if raw.startswith("[") and raw.endswith("]"):
                    return raw
                ext_m = re.search(r"(\.[A-Za-z0-9]{1,8})$", raw)
                ext = ext_m.group(1) if ext_m else ""
                if raw in self.forward_map:
                    return self.forward_map[raw]
                n = self._seq.get("LOCAL_PATH", 0) + 1
                self._seq["LOCAL_PATH"] = n
                token = f"[LOCAL_PATH_{n}{ext}]"
                self.forward_map[raw] = token
                self.reverse_map[token] = raw
                self.counts["LOCAL_PATH"] = self.counts.get("LOCAL_PATH", 0) + 1
                return token

            out = _WIN_PATH_RE.sub(_repl_path, out)
            out = _POSIX_PATH_RE.sub(_repl_path, out)

        # 3. PII: Email, Phone, IPv4
        if privacy.mask_pii:
            out = _EMAIL_RE.sub(lambda m: self.token_for(m.group(0), "EMAIL"), out)
            out = _CN_PHONE_RE.sub(lambda m: self.token_for(m.group(0), "PHONE"), out)
            out = _IPV4_RE.sub(
                lambda m: m.group(0)
                if m.group(0).startswith(("127.", "0."))
                else self.token_for(m.group(0), "IP"),
                out,
            )

        # 4. Bio sequences (>= 24 uppercase amino-acid / nucleotide chars)
        if privacy.mask_bio_sequences:
            out = _BIOSEQ_RE.sub(lambda m: self.token_for(m.group(0), "BIOSEQ"), out)

        # 5. Optional SMILES-like chemical formulas
        if privacy.mask_smiles:
            def _repl_smiles(m: re.Match[str]) -> str:
                raw = m.group(0)
                if raw.startswith(("[", "http://", "https://")) or "/" in raw:
                    return raw
                # Require chemical structure indicators to avoid ordinary words/code
                if not any(ch in raw for ch in ("(", "=", "#")) and not re.search(r"[CNOSPF]\d", raw):
                    return raw
                return self.token_for(raw, "SMILES")

            out = _SMILES_RE.sub(_repl_smiles, out)

        # 6. Optional precise experimental floating-point metrics (>= 3 decimal places)
        if privacy.obfuscate_numbers:
            out = _PRECISE_NUM_RE.sub(lambda m: self.token_for(m.group(0), "METRIC"), out)

        return out

    def restore_text(self, text: str) -> str:
        if not text or not self.restore_enabled or not self.reverse_map:
            return text
        out = text
        for token in sorted(self.reverse_map, key=len, reverse=True):
            out = out.replace(token, self.reverse_map[token])
        return out

    def restore_obj(self, value: Any) -> Any:
        if not self.restore_enabled or not self.reverse_map:
            return value
        if isinstance(value, str):
            return self.restore_text(value)
        if isinstance(value, list):
            return [self.restore_obj(v) for v in value]
        if isinstance(value, dict):
            return {k: self.restore_obj(v) for k, v in value.items()}
        return value

    def report(self) -> dict[str, Any]:
        return {
            "mode": self.mode,
            "target_host": self.target_host,
            "is_local": self.is_local,
            "total_masked": self.total_masked,
            "counts": dict(self.counts),
            "restored": bool(self.restore_enabled and self.total_masked > 0),
        }


class StreamingRestorer:
    """Safely restores masked placeholders across arbitrary streaming text chunk boundaries."""

    def __init__(self, session: PrivacySession) -> None:
        self.session = session
        self._buf = ""
        self._tokens = tuple(session.reverse_map.keys())
        self._max_len = max((len(t) for t in self._tokens), default=0)

    def feed(self, delta: str) -> str:
        if not delta:
            return ""
        if not self.session.restore_enabled or not self._tokens or self._max_len == 0:
            return delta
        self._buf += delta
        hold = 0
        max_k = min(len(self._buf), self._max_len - 1)
        for k in range(max_k, 0, -1):
            suf = self._buf[-k:]
            if any(tok.startswith(suf) for tok in self._tokens):
                hold = k
                break
        cut = len(self._buf) - hold
        if cut <= 0:
            return ""
        ready = self._buf[:cut]
        self._buf = self._buf[cut:]
        return self.session.restore_text(ready)

    def flush(self) -> str:
        if not self._buf:
            return ""
        out = self.session.restore_text(self._buf)
        self._buf = ""
        return out


def sanitize_messages(
    messages: list[dict[str, Any]],
    privacy: PrivacyConfig,
    base_url: str,
    model_name: str = "",
) -> tuple[list[dict[str, Any]], PrivacySession]:
    """Sanitize chat message payloads before outbound dispatch and return reversible session."""
    local = is_local_url(base_url)
    host = urlparse(base_url).hostname or base_url
    session = PrivacySession(
        mode=privacy.mode,
        target_host=host,
        is_local=local,
        restore_enabled=privacy.restore_in_response,
    )
    if privacy.mode != "shield" or local:
        record_audit(target_host=host, model=model_name, mode=privacy.mode, is_local=local, counts={}, blocked=False)
        return list(messages), session

    sanitized: list[dict[str, Any]] = []
    for msg in messages:
        copy = dict(msg)
        content = copy.get("content")
        if isinstance(content, str):
            copy["content"] = session.sanitize_text(content, privacy)
        elif isinstance(content, list):
            new_blocks = []
            for b in content:
                if isinstance(b, dict) and isinstance(b.get("text"), str):
                    nb = dict(b)
                    nb["text"] = session.sanitize_text(nb["text"], privacy)
                    new_blocks.append(nb)
                else:
                    new_blocks.append(b)
            copy["content"] = new_blocks
        sanitized.append(copy)

    # Gently tell cloud model to preserve opaque placeholders verbatim so local restoration is exact
    if session.total_masked > 0:
        notice = (
            "【占位符保持指令】用户输入中包含形如 [COMPOUND_1]、[TERM_1]、[LOCAL_PATH_1]、[BIOSEQ_1] 的脱敏占位符，"
            "请在分析和回答中原样保留这些占位符，切勿翻译、拆解或改写方括号内的编号。"
        )
        if sanitized and sanitized[0].get("role") == "system" and isinstance(sanitized[0].get("content"), str):
            sanitized[0] = {**sanitized[0], "content": sanitized[0]["content"] + "\n\n" + notice}
        else:
            sanitized.insert(0, {"role": "system", "content": notice})

    record_audit(
        target_host=host,
        model=model_name,
        mode=privacy.mode,
        is_local=False,
        counts=session.counts,
        blocked=False,
    )
    return sanitized, session


def preview_sanitization(text: str, privacy: PrivacyConfig, target_url: str = "https://api.openai.com/v1") -> dict[str, Any]:
    """Dry-run Privacy Shield on user text so researchers can inspect exact outbound masking."""
    local = is_local_url(target_url)
    blocked = privacy.mode == "local_only" and not local
    session = PrivacySession(
        mode=privacy.mode,
        target_host=urlparse(target_url).hostname or target_url,
        is_local=local,
        restore_enabled=privacy.restore_in_response,
    )
    sanitized = "" if blocked else session.sanitize_text(text, privacy)
    restored = "" if blocked else session.restore_text(sanitized)
    mappings = [
        {"placeholder": placeholder, "category": placeholder.strip("[]").rsplit("_", 1)[0], "length": len(orig)}
        for orig, placeholder in session.forward_map.items()
    ]
    return {
        "mode": privacy.mode,
        "blocked": blocked,
        "is_local": local,
        "sanitized_text": sanitized,
        "restored_text": restored,
        "total_masked": session.total_masked,
        "counts": dict(session.counts),
        "mappings": mappings,
    }


def record_audit(
    *,
    target_host: str,
    model: str,
    mode: str,
    is_local: bool,
    counts: dict[str, int],
    blocked: bool,
) -> None:
    _AUDIT_LOCK_LOG.appendleft(
        {
            "ts": round(time.time(), 2),
            "target_host": target_host,
            "model": model,
            "mode": mode,
            "is_local": is_local,
            "total_masked": sum(counts.values()),
            "counts": dict(counts),
            "blocked": blocked,
        }
    )


def get_recent_audits(limit: int = 25) -> list[dict[str, Any]]:
    return list(_AUDIT_LOCK_LOG)[: max(1, min(limit, 40))]
