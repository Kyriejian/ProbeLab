"""Round 6B: Pure-stdlib offline RFC 8032 Ed25519 & HMAC-SHA256 commercial licensing & entitlements engine."""
from __future__ import annotations

import base64
import datetime
import hashlib
import hmac
import json
import os
import re
from pathlib import Path
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from .. import config

router = APIRouter(prefix="/api/license", tags=["license"])

LICENSE_PREFIX = "PL1"

# ---- Pure Python Standard-Library RFC 8032 Ed25519 ----
# Field prime p = 2^255 - 19, subgroup order L, twisted Edwards constant d = -121665/121666 mod p.
_ED_P = (1 << 255) - 19
_ED_L = (1 << 252) + 27742317777372353535851937790883648493
_ED_D = (-121665 * pow(121666, _ED_P - 2, _ED_P)) % _ED_P
_ED_I = pow(2, (_ED_P - 1) // 4, _ED_P)
_ED_NEUTRAL = (0, 1, 1, 0)


def _ed_recover_x(y: int, sign: int) -> int | None:
    if y >= _ED_P:
        return None
    x2 = ((y * y - 1) * pow((_ED_D * y * y + 1) % _ED_P, _ED_P - 2, _ED_P)) % _ED_P
    if x2 == 0:
        return None if sign else 0
    x = pow(x2, (_ED_P + 3) // 8, _ED_P)
    if (x * x - x2) % _ED_P != 0:
        x = (x * _ED_I) % _ED_P
    if (x * x - x2) % _ED_P != 0:
        return None
    if (x & 1) != sign:
        x = _ED_P - x
    return x


def _ed_base_point() -> tuple[int, int, int, int]:
    by = (4 * pow(5, _ED_P - 2, _ED_P)) % _ED_P
    bx = _ed_recover_x(by, 0)
    assert bx is not None
    return (bx, by, 1, (bx * by) % _ED_P)


_ED_B = _ed_base_point()


def _ed_point_add(
    p1: tuple[int, int, int, int], p2: tuple[int, int, int, int]
) -> tuple[int, int, int, int]:
    x1, y1, z1, t1 = p1
    x2, y2, z2, t2 = p2
    a = ((y1 - x1) * (y2 - x2)) % _ED_P
    b = ((y1 + x1) * (y2 + x2)) % _ED_P
    c = (t1 * 2 * _ED_D * t2) % _ED_P
    d = (z1 * 2 * z2) % _ED_P
    e = (b - a) % _ED_P
    f = (d - c) % _ED_P
    g = (d + c) % _ED_P
    h = (b + a) % _ED_P
    return ((e * f) % _ED_P, (g * h) % _ED_P, (f * g) % _ED_P, (e * h) % _ED_P)


def _ed_point_mul(scalar: int, point: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    acc = _ED_NEUTRAL
    cur = point
    k = scalar
    while k > 0:
        if k & 1:
            acc = _ed_point_add(acc, cur)
        cur = _ed_point_add(cur, cur)
        k >>= 1
    return acc


def _ed_point_equal(p1: tuple[int, int, int, int], p2: tuple[int, int, int, int]) -> bool:
    x1, y1, z1, _ = p1
    x2, y2, z2, _ = p2
    return (x1 * z2 - x2 * z1) % _ED_P == 0 and (y1 * z2 - y2 * z1) % _ED_P == 0


def _ed_point_compress(point: tuple[int, int, int, int]) -> bytes:
    x, y, z, _ = point
    zinv = pow(z, _ED_P - 2, _ED_P)
    ax = (x * zinv) % _ED_P
    ay = (y * zinv) % _ED_P
    return (ay | ((ax & 1) << 255)).to_bytes(32, "little")


def _ed_point_decompress(raw: bytes) -> tuple[int, int, int, int] | None:
    if len(raw) != 32:
        return None
    val = int.from_bytes(raw, "little")
    sign = val >> 255
    y = val & ((1 << 255) - 1)
    x = _ed_recover_x(y, sign)
    if x is None:
        return None
    return (x, y, 1, (x * y) % _ED_P)


def _ed_expand_seed(seed: bytes) -> tuple[int, bytes]:
    if len(seed) != 32:
        raise ValueError("Ed25519 私钥种子必须为 32 字节。")
    digest = hashlib.sha512(seed).digest()
    scalar = int.from_bytes(digest[:32], "little")
    scalar &= (1 << 254) - 8
    scalar |= 1 << 254
    return scalar, digest[32:]


def ed25519_public_key_from_seed(seed: bytes) -> bytes:
    """Derive the 32-byte RFC 8032 Ed25519 public key from a 32-byte secret seed."""
    scalar, _ = _ed_expand_seed(seed)
    return _ed_point_compress(_ed_point_mul(scalar, _ED_B))


def ed25519_sign(seed: bytes, message: bytes) -> bytes:
    """Sign `message` with a 32-byte RFC 8032 Ed25519 secret seed -> 64-byte signature."""
    scalar, prefix = _ed_expand_seed(seed)
    pubkey = _ed_point_compress(_ed_point_mul(scalar, _ED_B))
    r = int.from_bytes(hashlib.sha512(prefix + message).digest(), "little") % _ED_L
    r_bytes = _ed_point_compress(_ed_point_mul(r, _ED_B))
    k = int.from_bytes(hashlib.sha512(r_bytes + pubkey + message).digest(), "little") % _ED_L
    s = (r + k * scalar) % _ED_L
    return r_bytes + s.to_bytes(32, "little")


def ed25519_verify(public_key: bytes, message: bytes, signature: bytes) -> bool:
    """Verify a 64-byte RFC 8032 Ed25519 signature against a 32-byte public key."""
    if len(public_key) != 32 or len(signature) != 64:
        return False
    a_point = _ed_point_decompress(public_key)
    if a_point is None:
        return False
    # Reject all small-order / torsion public keys (including neutral element)
    if _ed_point_equal(_ed_point_mul(8, a_point), _ED_NEUTRAL):
        return False
    r_bytes = signature[:32]
    r_point = _ed_point_decompress(r_bytes)
    if r_point is None:
        return False
    s = int.from_bytes(signature[32:], "little")
    if s >= _ED_L:
        return False
    k = int.from_bytes(hashlib.sha512(r_bytes + public_key + message).digest(), "little") % _ED_L
    lhs = _ed_point_mul(s, _ED_B)
    rhs = _ed_point_add(r_point, _ed_point_mul(k, a_point))
    return _ed_point_equal(lhs, rhs)


# ---- Edition Entitlements Matrix & Commercial Ethics Ironclad Rule ----

# Built-in commercial release Ed25519 public key (private key NEVER committed to repository).
# Nothing-up-my-sleeve prime-order curve point (discrete log unknown) until release builds inject the HSM public key.
DEFAULT_ED25519_PUBLIC_KEYS: dict[str, str] = {
    "probelab-prod-2027-ed25519": "35518e9a5f362c09df4ca63b84d529b31672cb5e4d65ad3dba7b3e1abc4d3f3c",
}

CORE_LOCAL_RIGHTS: dict[str, bool] = {
    "can_read_local_data": True,
    "can_export_archive": True,
    "can_export_paper": True,
    "can_run_offline_stats": True,
}

EDITION_ENTITLEMENTS: dict[str, dict[str, Any]] = {
    "community": {
        **CORE_LOCAL_RIGHTS,
        "max_parallel_agents": 2,
        "multi_model_council": False,
        "batch_literature_matrix": False,
        "team_seat_management": False,
        "priority_support": False,
    },
    "pro": {
        **CORE_LOCAL_RIGHTS,
        "max_parallel_agents": 6,
        "multi_model_council": True,
        "batch_literature_matrix": True,
        "team_seat_management": False,
        "priority_support": True,
    },
    "lab": {
        **CORE_LOCAL_RIGHTS,
        "max_parallel_agents": 16,
        "multi_model_council": True,
        "batch_literature_matrix": True,
        "team_seat_management": True,
        "priority_support": True,
    },
}


def entitlements_for(edition: str) -> dict[str, Any]:
    ed = edition if edition in EDITION_ENTITLEMENTS else "community"
    merged = dict(EDITION_ENTITLEMENTS[ed])
    # Ironclad local-first data sovereignty: never lock out local reading, archive/paper export, or offline stats.
    merged.update(CORE_LOCAL_RIGHTS)
    return merged


_B64URL_RE = re.compile(r"^[A-Za-z0-9_-]+$")


def _b64url_encode(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64url_decode(text: str) -> bytes:
    cleaned = str(text or "").strip()
    if not cleaned or not _B64URL_RE.fullmatch(cleaned) or len(cleaned) % 4 == 1:
        raise ValueError("非法 Base64URL 字段。")
    pad = "=" * ((4 - len(cleaned) % 4) % 4)
    return base64.urlsafe_b64decode((cleaned + pad).encode("ascii"))


def _parse_iso_utc(raw: str | None) -> datetime.datetime | None:
    if raw is None or not str(raw).strip():
        return None
    text = str(raw).strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    dt = datetime.datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=datetime.timezone.utc)
    return dt.astimezone(datetime.timezone.utc)


def _decode_key_bytes(val: bytes | str) -> bytes:
    if isinstance(val, (bytes, bytearray)):
        return bytes(val)
    text = str(val or "").strip()
    if len(text) == 64 and all(c in "0123456789abcdefABCDEF" for c in text):
        return bytes.fromhex(text)
    return _b64url_decode(text)


def _configured_ed25519_public_keys(extra: dict[str, bytes | str] | None = None) -> dict[str, bytes]:
    keys: dict[str, bytes] = {
        kid: _decode_key_bytes(hex_pk) for kid, hex_pk in DEFAULT_ED25519_PUBLIC_KEYS.items()
    }
    if getattr(config, "IS_FROZEN", False):
        return keys
    env_json = (os.environ.get("PROBELAB_LICENSE_ED25519_PUBKEYS") or "").strip()
    if env_json:
        try:
            parsed = json.loads(env_json)
            if isinstance(parsed, dict):
                for kid, kval in parsed.items():
                    keys[str(kid)] = _decode_key_bytes(str(kval))
        except Exception:
            pass
    if extra:
        for kid, kval in extra.items():
            keys[str(kid)] = _decode_key_bytes(kval)
    return keys


def _configured_hmac_secrets(extra: dict[str, bytes | str] | None = None) -> dict[str, bytes]:
    if getattr(config, "IS_FROZEN", False):
        return {}
    secrets_map: dict[str, bytes] = {}
    env_single = (os.environ.get("PROBELAB_LICENSE_HMAC_SECRET") or "").strip()
    if env_single:
        secrets_map["default"] = env_single.encode("utf-8")
    env_json = (os.environ.get("PROBELAB_LICENSE_HMAC_SECRETS") or "").strip()
    if env_json:
        try:
            parsed = json.loads(env_json)
            if isinstance(parsed, dict):
                for kid, sval in parsed.items():
                    secrets_map[str(kid)] = str(sval).encode("utf-8")
        except Exception:
            pass
    if extra:
        for kid, sval in extra.items():
            secrets_map[str(kid)] = bytes(sval) if isinstance(sval, (bytes, bytearray)) else str(sval).encode("utf-8")
    return secrets_map


def issue_ed25519_license(
    *,
    seed: bytes,
    edition: str,
    licensee: str,
    seats: int = 1,
    issued_at: str | None = None,
    expires_at: str | None = None,
    key_id: str = "probelab-prod-2027-ed25519",
) -> str:
    """Issue a `PL1.<payload>.<sig>` token signed with an RFC 8032 Ed25519 seed."""
    if edition not in EDITION_ENTITLEMENTS:
        raise ValueError(f"不支持的许可证版本：{edition}")
    payload = {
        "edition": edition,
        "licensee": str(licensee or "").strip(),
        "seats": max(1, int(seats)),
        "issued_at": issued_at or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "expires_at": expires_at,
        "alg": "ed25519",
        "key_id": str(key_id or "probelab-prod-2027-ed25519"),
    }
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True, ensure_ascii=False).encode("utf-8"))
    signing_input = f"{LICENSE_PREFIX}.{payload_b64}".encode("ascii")
    sig = ed25519_sign(seed, signing_input)
    return f"{LICENSE_PREFIX}.{payload_b64}.{_b64url_encode(sig)}"


def issue_hmac_license(
    *,
    secret: bytes | str,
    edition: str,
    licensee: str,
    seats: int = 1,
    issued_at: str | None = None,
    expires_at: str | None = None,
    key_id: str = "default",
) -> str:
    """Issue a `PL1.<payload>.<sig>` token authenticated with HMAC-SHA256 (self-hosted/test mode)."""
    if edition not in EDITION_ENTITLEMENTS:
        raise ValueError(f"不支持的许可证版本：{edition}")
    key_bytes = bytes(secret) if isinstance(secret, (bytes, bytearray)) else str(secret).encode("utf-8")
    payload = {
        "edition": edition,
        "licensee": str(licensee or "").strip(),
        "seats": max(1, int(seats)),
        "issued_at": issued_at or datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "expires_at": expires_at,
        "alg": "hmac-sha256",
        "key_id": str(key_id or "default"),
    }
    payload_b64 = _b64url_encode(json.dumps(payload, separators=(",", ":"), sort_keys=True, ensure_ascii=False).encode("utf-8"))
    signing_input = f"{LICENSE_PREFIX}.{payload_b64}".encode("ascii")
    mac = hmac.new(key_bytes, signing_input, hashlib.sha256).digest()
    return f"{LICENSE_PREFIX}.{payload_b64}.{_b64url_encode(mac)}"


def verify_license_token(
    token: str,
    *,
    ed25519_public_keys: dict[str, bytes | str] | None = None,
    hmac_secrets: dict[str, bytes | str] | None = None,
    now: datetime.datetime | None = None,
) -> dict[str, Any]:
    """Offline verify a `PL1.<payload>.<sig>` license token with graceful degradation to community."""
    raw = str(token or "").strip()
    if not raw:
        return {
            "status": "community_default",
            "valid": True,
            "edition": "community",
            "licensed_edition": None,
            "licensee": "",
            "seats": 1,
            "issued_at": None,
            "expires_at": None,
            "alg": None,
            "key_id": None,
            "offline_verified": True,
            "entitlements": entitlements_for("community"),
            "message": "当前使用社区版（免费本地优先），全部本地科研数据读写与导出功能永久可用。",
        }

    parts = raw.split(".")
    if len(parts) != 3 or parts[0] != LICENSE_PREFIX:
        return _degraded_result("invalid_format", "许可证格式非法，须为 PL1.<payload>.<signature> 格式。")

    _, payload_b64, sig_b64 = parts
    try:
        payload_bytes = _b64url_decode(payload_b64)
        payload = json.loads(payload_bytes.decode("utf-8"))
        sig_bytes = _b64url_decode(sig_b64)
    except Exception:
        return _degraded_result("invalid_format", "许可证载荷或签名 Base64URL/JSON 解码失败。")

    if not isinstance(payload, dict):
        return _degraded_result("invalid_format", "许可证载荷必须为 JSON 对象。")

    edition = str(payload.get("edition") or "").strip().lower()
    if edition not in EDITION_ENTITLEMENTS:
        return _degraded_result("invalid_format", f"许可证版本字段无效：{edition!r}。")

    alg = str(payload.get("alg") or "").strip().lower()
    key_id = str(payload.get("key_id") or "").strip()
    licensee = str(payload.get("licensee") or "").strip()
    issued_at = payload.get("issued_at")
    expires_at = payload.get("expires_at")
    signing_input = f"{LICENSE_PREFIX}.{payload_b64}".encode("ascii")

    sig_valid = False
    if alg == "ed25519":
        pubkeys = _configured_ed25519_public_keys(ed25519_public_keys)
        pk = pubkeys.get(key_id)
        if pk is not None:
            sig_valid = ed25519_verify(pk, signing_input, sig_bytes)
    elif alg == "hmac-sha256":
        if getattr(config, "IS_FROZEN", False):
            return _degraded_result(
                "invalid_format",
                "桌面发行版禁用 HMAC-SHA256 许可证验签，仅支持内置 Ed25519 公钥。",
            )
        secrets_map = _configured_hmac_secrets(hmac_secrets)
        sec = secrets_map.get(key_id)
        if sec is not None:
            expected = hmac.new(sec, signing_input, hashlib.sha256).digest()
            sig_valid = hmac.compare_digest(expected, sig_bytes)
    else:
        return _degraded_result("invalid_format", f"不支持的签名算法：{alg!r}。")

    if not sig_valid:
        return _degraded_result(
            "invalid_signature",
            "许可证数字签名校验失败（密钥不匹配或内容已被篡改），已安全回退社区版并保留全部本地数据访问与导出权益。",
        )

    raw_seats = payload.get("seats", 1)
    if isinstance(raw_seats, bool):
        return _degraded_result("invalid_format", "许可证席位数 seats 字段格式无效。")
    try:
        seats = max(1, int(1 if raw_seats is None else raw_seats))
    except (TypeError, ValueError):
        return _degraded_result("invalid_format", "许可证席位数 seats 字段格式无效。")

    if issued_at is not None and str(issued_at).strip():
        try:
            _parse_iso_utc(str(issued_at))
        except Exception:
            return _degraded_result("invalid_format", "许可证签发时间 issued_at 格式无效。")

    if now is None:
        now_dt = datetime.datetime.now(datetime.timezone.utc)
    elif now.tzinfo is None:
        now_dt = now.replace(tzinfo=datetime.timezone.utc)
    else:
        now_dt = now.astimezone(datetime.timezone.utc)

    try:
        exp_dt = _parse_iso_utc(expires_at)
    except Exception:
        return _degraded_result("invalid_format", "许可证到期时间 expires_at 格式无效。")

    if exp_dt is not None and exp_dt < now_dt:
        return {
            "status": "expired",
            "valid": False,
            "edition": "community",
            "licensed_edition": edition,
            "licensee": licensee,
            "seats": seats,
            "issued_at": issued_at,
            "expires_at": expires_at,
            "alg": alg,
            "key_id": key_id,
            "offline_verified": True,
            "entitlements": entitlements_for("community"),
            "message": "许可证已过期，已自动降级为社区版；您的全部本地科研数据读写、归档导出、论文导出与离线统计功能依然完全可用。",
        }

    return {
        "status": "active",
        "valid": True,
        "edition": edition,
        "licensed_edition": edition,
        "licensee": licensee,
        "seats": seats,
        "issued_at": issued_at,
        "expires_at": expires_at,
        "alg": alg,
        "key_id": key_id,
        "offline_verified": True,
        "entitlements": entitlements_for(edition),
        "message": f"许可证离线验签通过，当前版本：{edition}。",
    }


def _degraded_result(status: str, message: str) -> dict[str, Any]:
    return {
        "status": status,
        "valid": False,
        "edition": "community",
        "licensed_edition": None,
        "licensee": "",
        "seats": 1,
        "issued_at": None,
        "expires_at": None,
        "alg": None,
        "key_id": None,
        "offline_verified": True,
        "entitlements": entitlements_for("community"),
        "message": message,
    }


def _license_data_dir() -> Path:
    env_dir = (os.environ.get("PROBELAB_DATA_DIR") or "").strip()
    if env_dir:
        return Path(env_dir).expanduser().resolve()
    rt = Path(config.RUNTIME_DIR).resolve()
    if rt.name == "runtime":
        return rt.parent
    return Path(config.DATA_ROOT).resolve()


def _license_file_path() -> Path:
    return _license_data_dir() / "license.json"


def get_license_status() -> dict[str, Any]:
    """Read local `license.json` (if present) and offline-verify without any network call."""
    lic_path = _license_file_path()
    if not lic_path.is_file():
        return verify_license_token("")
    try:
        data = json.loads(lic_path.read_text(encoding="utf-8"))
        token = str(data.get("license_key") or "").strip() if isinstance(data, dict) else ""
    except Exception:
        return _degraded_result("invalid_format", "本地 license.json 文件损坏，已安全回退社区版。")
    return verify_license_token(token)


def activate_license(license_key: str) -> dict[str, Any]:
    token = str(license_key or "").strip()
    if not token:
        raise ValueError("许可证密钥不能为空。")
    result = verify_license_token(token)
    if not result.get("valid") or result.get("status") != "active":
        raise ValueError(str(result.get("message") or "许可证校验失败。"))
    lic_path = _license_file_path()
    lic_path.parent.mkdir(parents=True, exist_ok=True)
    record = {
        "license_key": token,
        "activated_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    tmp = lic_path.with_suffix(".tmp")
    tmp.write_text(json.dumps(record, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(lic_path)
    return {"ok": True, **result}


def remove_license() -> dict[str, Any]:
    lic_path = _license_file_path()
    removed = False
    if lic_path.is_file():
        lic_path.unlink()
        removed = True
    return {"ok": True, "removed": removed, **verify_license_token("")}


class ActivateLicenseReq(BaseModel):
    license_key: str = Field(..., min_length=1, max_length=8192)


@router.get("/status")
def api_license_status() -> dict[str, Any]:
    return get_license_status()


@router.post("/activate")
def api_license_activate(req: ActivateLicenseReq) -> dict[str, Any]:
    try:
        return activate_license(req.license_key)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc


@router.delete("")
def api_license_delete() -> dict[str, Any]:
    return remove_license()
