"""Async scientific image generation/editing queue, local gallery cache, and prompt templates."""
from __future__ import annotations

import asyncio
import base64
import uuid
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import httpx

from .. import storage
from ..agents.llm_client import _openai_endpoint
from ..agents.privacy import (
    PrivacyBlockedError,
    PrivacySession,
    check_endpoint_allowed,
    extra_privacy_headers,
    is_local_url,
    record_audit,
)
from ..config import IMAGE_HISTORY_DIR, load_config
from .vectorizer import validate_safe_svg, vectorize_raster_bytes

LOCAL_ONLY_IMAGE_BLOCK_MSG = "已开启纯本地隐私隔离，已阻止向云端生图接口发送 Prompt 与参考图"

MAX_ACTIVE_JOBS = 8

IMAGE_TEMPLATES: list[dict[str, str]] = [
    {
        "id": "graphical-abstract",
        "title": "Nature/Cell 顶刊 Graphical Abstract",
        "category": "期刊摘要图",
        "prompt": "Clean Nature-journal graphical abstract illustrating a multi-stage biomedical research pipeline, crisp vector aesthetic, soft teal and navy palette, white background, balanced horizontal three-panel layout, publication ready, minimal text labels.",
    },
    {
        "id": "architecture-diagram",
        "title": "AI / 深度学习模型架构图",
        "category": "算法架构",
        "prompt": "Clean NeurIPS/ICML style neural network architecture diagram showing encoder, gated cross-attention block, latent reasoning module, and multi-task decoder, crisp flat geometric blocks, subtle pastel fills, high-contrast arrows on pure white background.",
    },
    {
        "id": "cell-mechanism",
        "title": "细胞与分子信号通路机制图",
        "category": "生命科学",
        "prompt": "Scientific textbook illustration of a cellular signaling pathway across a lipid bilayer membrane, receptor binding, phosphorylation cascade, and nuclear transcription activation, BioRender-inspired clean vector style, white background.",
    },
    {
        "id": "materials-nanostructure",
        "title": "材料与纳米结构示意图",
        "category": "物理材料",
        "prompt": "High-precision scientific schematic of a layered 2D heterostructure catalyst with adsorbed molecular species and electron transfer arrows, clean isometric 3D scientific illustration, soft studio lighting, white background.",
    },
    {
        "id": "experimental-workflow",
        "title": "实验流程与闭环验证图",
        "category": "实验设计",
        "prompt": "Scientific workflow diagram with four connected rounded cards: Sample Preparation, High-Throughput Screening, Computational Modeling, and Statistical Validation, modern flat academic infographic style, colorblind-safe Okabe-Ito palette.",
    },
    {
        "id": "protein-complex",
        "title": "蛋白质-配体结合口袋示意",
        "category": "结构生物学",
        "prompt": "Clean structural biology illustration of a ribbon-style protein binding pocket interacting with a small-molecule inhibitor, highlighted hydrogen bonds and hydrophobic surface contour, crisp scientific publication aesthetic, white background.",
    },
]

_QUEUE_SEMAPHORE = asyncio.Semaphore(2)


def _image_credentials() -> tuple[str, str, str]:
    cfg = load_config()
    if cfg.image.use_chat_credentials:
        return cfg.chat.base_url, cfg.chat.api_key, cfg.image.model
    return cfg.image.base_url, cfg.image.api_key, cfg.image.model


async def submit_image_job(
    prompt: str,
    size: str | None = None,
    count: int = 1,
    model: str | None = None,
    reference_bytes: bytes | None = None,
    reference_name: str | None = None,
) -> dict[str, Any]:
    active = [j for j in storage.list_image_jobs(limit=50) if j["status"] in {"pending", "running"}]
    if len(active) >= MAX_ACTIVE_JOBS:
        raise ValueError(f"当前排队/生成中的图像任务已达上限（{MAX_ACTIVE_JOBS} 个），请稍候再提交。")

    cfg = load_config()
    privacy = cfg.privacy
    base_url, api_key, default_model = _image_credentials()
    chosen_model = (model or default_model or "gpt-image-1").strip()
    chosen_size = (size or cfg.image.default_size or "1024x1024").strip()
    chosen_count = max(1, min(4, int(count or 1)))
    raw_prompt = prompt.strip() or "Preserve composition and refine clarity"

    # Enforce privacy firewall BEFORE touching disk, queuing, or sending any network request.
    try:
        check_endpoint_allowed(base_url, privacy, model_name=chosen_model)
    except PrivacyBlockedError:
        failed_job = storage.create_image_job(
            prompt=raw_prompt,
            model=chosen_model,
            size=chosen_size,
            count=chosen_count,
            kind="raster",
            reference_file=None,
            metadata={"privacy_blocked": True, "privacy_mode": privacy.mode},
        )
        return (
            storage.update_image_job(
                failed_job["id"],
                status="error",
                error=LOCAL_ONLY_IMAGE_BLOCK_MSG,
            )
            or failed_job
        )

    if not api_key.strip() and not is_local_url(base_url):
        raise ValueError("尚未配置生图 API Key，请在「AI 模型配置」中设置后重试。")

    target_host = urlparse(base_url).hostname or base_url
    is_local = is_local_url(base_url)
    psess = PrivacySession(
        mode=privacy.mode,
        target_host=target_host,
        is_local=is_local,
        restore_enabled=False,
    )
    sanitized_prompt = psess.sanitize_text(raw_prompt, privacy)
    if privacy.mode != "off" and not is_local:
        record_audit(
            target_host=target_host,
            model=chosen_model,
            mode=privacy.mode,
            is_local=False,
            counts=psess.counts,
            blocked=False,
        )

    IMAGE_HISTORY_DIR.mkdir(parents=True, exist_ok=True)

    ref_filename: str | None = None
    if reference_bytes:
        ext = Path(reference_name or "ref.png").suffix.lower()
        if ext not in {".png", ".jpg", ".jpeg", ".webp"}:
            ext = ".png"
        ref_filename = f"ref_{uuid.uuid4().hex[:12]}{ext}"
        (IMAGE_HISTORY_DIR / ref_filename).write_bytes(reference_bytes)

    job = storage.create_image_job(
        prompt=sanitized_prompt,
        model=chosen_model,
        size=chosen_size,
        count=chosen_count,
        kind="raster",
        reference_file=ref_filename,
        metadata={"privacy": psess.report()},
    )
    asyncio.create_task(_execute_image_job(job["id"], base_url, api_key))
    return job


async def _execute_image_job(job_id: str, base_url: str, api_key: str) -> None:
    async with _QUEUE_SEMAPHORE:
        job = storage.get_image_job(job_id)
        if not job:
            return
        storage.update_image_job(job_id, status="running")
        try:
            cfg = load_config()
            privacy = cfg.privacy
            # Re-verify privacy firewall right before outbound HTTP call (config may have changed while queued).
            try:
                check_endpoint_allowed(base_url, privacy, model_name=str(job.get("model") or ""))
            except PrivacyBlockedError:
                storage.update_image_job(job_id, status="error", error=LOCAL_ONLY_IMAGE_BLOCK_MSG)
                return

            is_local = is_local_url(base_url)
            target_host = urlparse(base_url).hostname or base_url
            psess = PrivacySession(
                mode=privacy.mode,
                target_host=target_host,
                is_local=is_local,
                restore_enabled=False,
            )
            outbound_prompt = psess.sanitize_text(str(job.get("prompt") or ""), privacy)

            headers = {
                **extra_privacy_headers(privacy),
                **({"Authorization": f"Bearer {api_key.strip()}"} if api_key.strip() else {}),
            }
            async with httpx.AsyncClient(timeout=httpx.Timeout(180.0, connect=30.0), follow_redirects=True) as client:
                if job.get("reference_file"):
                    ref_path = IMAGE_HISTORY_DIR / job["reference_file"]
                    url = _openai_endpoint(base_url, "/v1/images/edits")
                    files = {"image": (ref_path.name, ref_path.read_bytes(), "image/png")}
                    data = {
                        "model": job["model"],
                        "prompt": outbound_prompt,
                        "n": str(job["count"]),
                        "size": job["size"],
                    }
                    resp = await client.post(url, headers=headers, data=data, files=files)
                else:
                    url = _openai_endpoint(base_url, "/v1/images/generations")
                    payload = {
                        "model": job["model"],
                        "prompt": outbound_prompt,
                        "n": job["count"],
                        "size": job["size"],
                    }
                    resp = await client.post(url, headers={**headers, "Content-Type": "application/json"}, json=payload)

                if resp.status_code >= 400:
                    raise ValueError(f"生图服务返回 HTTP {resp.status_code}: {resp.text[:400]}")
                body = resp.json()
                saved_files: list[str] = []
                for idx, item in enumerate(body.get("data") or []):
                    fname = f"img_{job_id}_{idx}.png"
                    dest = IMAGE_HISTORY_DIR / fname
                    if item.get("b64_json"):
                        dest.write_bytes(base64.b64decode(item["b64_json"]))
                        saved_files.append(fname)
                    elif item.get("url"):
                        check_endpoint_allowed(str(item["url"]), privacy, model_name=str(job.get("model") or ""))
                        img_resp = await client.get(
                            item["url"],
                            headers={
                                **extra_privacy_headers(privacy),
                                "User-Agent": "ProbeLab/1.1",
                                "Accept": "image/*,*/*;q=0.8",
                            },
                        )
                        img_resp.raise_for_status()
                        dest.write_bytes(img_resp.content)
                        saved_files.append(fname)
                if not saved_files:
                    raise ValueError("生图接口成功响应但未返回图片数据。")
                storage.update_image_job(job_id, status="completed", result_files=saved_files, error=None)
        except PrivacyBlockedError:
            storage.update_image_job(job_id, status="error", error=LOCAL_ONLY_IMAGE_BLOCK_MSG)
        except Exception as exc:
            storage.update_image_job(job_id, status="error", error=str(exc))


def vectorize_gallery_image(raw_bytes: bytes, prompt: str = "Vectorized SVG", max_colors: int = 10) -> dict[str, Any]:
    IMAGE_HISTORY_DIR.mkdir(parents=True, exist_ok=True)
    svg, w, h, layers = vectorize_raster_bytes(raw_bytes, max_colors=max_colors)
    job = storage.create_image_job(
        prompt=prompt,
        model="local-svg-vectorizer",
        size=f"{w}x{h}",
        count=1,
        kind="vector",
        metadata={"color_layers": layers},
    )
    fname = f"vec_{job['id']}.svg"
    (IMAGE_HISTORY_DIR / fname).write_text(svg, encoding="utf-8")
    return storage.update_image_job(job["id"], status="completed", result_files=[fname]) or job


def update_gallery_svg(job_id: str, svg_text: str) -> dict[str, Any]:
    job = storage.get_image_job(job_id)
    if not job or not job.get("result_files"):
        raise ValueError("未找到对应的矢量图记录。")
    fname = job["result_files"][0]
    if not fname.endswith(".svg"):
        raise ValueError("该记录不是可编辑 SVG。")
    safe_svg = validate_safe_svg(svg_text)
    (IMAGE_HISTORY_DIR / fname).write_text(safe_svg, encoding="utf-8")
    return job
