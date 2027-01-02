"""Round 9: Publication-grade pre-export readiness gate (lineage, 300-DPI physics, quality gate).

Evaluates whether a Paper Studio manuscript is ready for DOCX or LaTeX ZIP export:
1. Upstream lineage freshness via ``analysis_lineage.list_stale_lineage`` and
   ``analysis_lineage.list_lineage_edges_for_targets`` (blocking when stale upstream
   analysis runs or crystals directly affect the manuscript or its figures).
2. Physical 300-DPI figure verification by inspecting real image headers (PNG ``IHDR`` /
   ``pHYs`` chunk, TIFF resolution tags, JPEG JFIF/EXIF density, SVG/PDF vector checks)
   and computing true effective DPI at 85 mm (single column) / 170 mm (double column).
3. Unified citation/crystal/privacy quality gate via ``quality_gate.run_paper_quality_gate``
   plus full-library count without the legacy 500-row cap.
4. Generates a host-path-free, secret-redacted ``export_audit_manifest.json`` containing
   UTC timestamp, per-figure DPI table, lineage status, quality summary, and SHA-256 hashes.
"""
from __future__ import annotations

from datetime import datetime, timezone
import hashlib
import json
import math
from pathlib import Path
import re
import struct
from typing import Any

from defusedxml import ElementTree as ET
from PIL import Image
from pypdf import PdfReader

from .. import storage
from ..db import analysis_lineage, pdf_citations_jobs
from . import quality_gate

DEFAULT_MIN_DPI = 300
NATURE_SINGLE_COL_MM = 85.0
NATURE_DOUBLE_COL_MM = 170.0
MM_PER_INCH = 25.4

RASTER_EXTS = frozenset({".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff", ".bmp"})
VECTOR_EXTS = frozenset({".svg", ".pdf"})

_INCLUDEGRAPHICS_RE = re.compile(r"\\includegraphics(?:\[[^\]]*\])?\{([^}]+)\}")
_CRYSTAL_URI_RE = re.compile(r"probelab://crystal/(cry_[A-Za-z0-9_]+)")
_CRYSTAL_BARE_ID_RE = re.compile(r"\b(cry_[0-9a-f]{6,32})\b")

# Privacy & path sanitization rules (zero host paths or secrets in export_audit_manifest.json)
_WIN_ABS_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_])[A-Za-z]:(?:\\|/)[^\s\"'<>|{}()\[\],;]+"
)
_POSIX_ABS_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_])/(?:Users|home|root|private/var|var/folders)/[^\s\"'<>|{}()\[\],;]+"
)
_SECRET_SCRUB_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\bsk-(?:proj-|ant-|live-|test-)?[A-Za-z0-9_\-]{6,}\b"), "[REDACTED_API_KEY]"),
    (re.compile(r"(?i)\bBearer\s+[A-Za-z0-9_\-\.=]{8,}\b"), "Bearer [REDACTED_TOKEN]"),
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{12,}\b"), "[REDACTED_GITHUB_TOKEN]"),
    (re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}\b"), "[REDACTED_GOOGLE_KEY]"),
    (re.compile(r"\bAKIA[0-9A-Z]{16}\b"), "[REDACTED_AWS_KEY]"),
)
_MAX_HASH_WORKSPACE_FILES = 1000


def _sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _sanitize_rel_path(raw_path: str) -> str:
    text = str(raw_path or "").strip().replace("\\", "/")
    if not text:
        return ""
    # Strip Windows drive letters or POSIX absolute prefixes if someone passed a host path
    if re.match(r"^[A-Za-z]:/", text) or text.startswith("/"):
        return Path(text).name
    parts = [p for p in text.split("/") if p not in ("", ".", "..")]
    return "/".join(parts)


def _scrub_text(value: str) -> str:
    out = str(value or "")
    for pat, repl in _SECRET_SCRUB_PATTERNS:
        out = pat.sub(repl, out)
    out = _WIN_ABS_PATH_RE.sub("[REDACTED_PATH]", out)
    out = _POSIX_ABS_PATH_RE.sub("[REDACTED_PATH]", out)
    return out


def sanitize_manifest_value(value: Any) -> Any:
    """Recursively scrub host absolute paths and secret tokens from manifest data."""
    if isinstance(value, str):
        return _scrub_text(value)
    if isinstance(value, list):
        return [sanitize_manifest_value(v) for v in value]
    if isinstance(value, dict):
        return {_scrub_text(str(k)): sanitize_manifest_value(v) for k, v in value.items()}
    return value


def _parse_png_chunks(raw_bytes: bytes) -> dict[str, Any]:
    """Read PNG ``IHDR`` pixel size and ``pHYs`` physical pixel density directly from bytes."""
    out: dict[str, Any] = {
        "width_px": 0,
        "height_px": 0,
        "dpi_x": None,
        "dpi_y": None,
        "dpi_source": "png_no_phys",
    }
    if len(raw_bytes) < 24 or raw_bytes[:8] != b"\x89PNG\r\n\x1a\n":
        return out
    pos = 8
    total = len(raw_bytes)
    while pos + 12 <= total:
        length, ctype = struct.unpack(">I4s", raw_bytes[pos : pos + 8])
        data_start = pos + 8
        data_end = data_start + length
        if data_end + 4 > total:
            break
        cdata = raw_bytes[data_start:data_end]
        if ctype == b"IHDR" and len(cdata) >= 8:
            w, h = struct.unpack(">II", cdata[:8])
            out["width_px"] = int(w)
            out["height_px"] = int(h)
        elif ctype == b"pHYs" and len(cdata) >= 9:
            ppu_x, ppu_y, unit = struct.unpack(">IIB", cdata[:9])
            if unit == 1 and ppu_x > 0 and ppu_y > 0:
                # 1 inch = 0.0254 m -> round to 1 decimal so 11811 px/m evaluates as 300.0 DPI
                out["dpi_x"] = round(ppu_x * 0.0254, 1)
                out["dpi_y"] = round(ppu_y * 0.0254, 1)
                out["dpi_source"] = "png_phys_meter"
            elif unit == 0:
                out["dpi_source"] = "png_phys_aspect_only"
        elif ctype == b"IEND":
            break
        pos = data_end + 4
    return out


def _rational_to_float(val: Any) -> float | None:
    if val is None:
        return None
    if isinstance(val, (int, float)):
        return float(val)
    if isinstance(val, tuple) and len(val) == 2 and val[1]:
        return float(val[0]) / float(val[1])
    if hasattr(val, "numerator") and hasattr(val, "denominator") and val.denominator:
        return float(val.numerator) / float(val.denominator)
    try:
        return float(val)
    except (TypeError, ValueError):
        return None


def _extract_pil_dpi(im: Image.Image, ext: str) -> tuple[float | None, float | None, str]:
    raw_dpi = im.info.get("dpi")
    if isinstance(raw_dpi, tuple) and len(raw_dpi) >= 2:
        dx = _rational_to_float(raw_dpi[0])
        dy = _rational_to_float(raw_dpi[1])
        if dx and dy and dx > 0 and dy > 0:
            src = "jfif_dpi" if ext in {".jpg", ".jpeg"} else ("tiff_resolution" if ext in {".tif", ".tiff"} else "pil_dpi")
            return round(dx, 1), round(dy, 1), src

    # Fallback: explicit TIFF tag_v2 (282 XResolution, 283 YResolution, 296 ResolutionUnit)
    tag_v2 = getattr(im, "tag_v2", None)
    if tag_v2:
        xr = _rational_to_float(tag_v2.get(282))
        yr = _rational_to_float(tag_v2.get(283))
        unit = int(tag_v2.get(296) or 2)
        if xr and yr and xr > 0 and yr > 0:
            factor = 2.54 if unit == 3 else 1.0  # 3 = cm, 2 = inch
            return round(xr * factor, 1), round(yr * factor, 1), "tiff_tag_v2"

    # Fallback: JPEG / TIFF EXIF tags
    try:
        exif = im.getexif()
        if exif:
            xr = _rational_to_float(exif.get(282))
            yr = _rational_to_float(exif.get(283))
            unit = int(exif.get(296) or 2)
            if xr and yr and xr > 0 and yr > 0:
                factor = 2.54 if unit == 3 else 1.0
                return round(xr * factor, 1), round(yr * factor, 1), "exif_resolution"
    except (OSError, TypeError, ValueError):
        pass

    return None, None, "no_dpi_metadata"


def inspect_figure_physical_dpi(
    cwd: Path | None,
    rel_path: str,
    *,
    figure_id: str = "",
    label: str = "",
    layout_span: str = "single",
    min_dpi: int = DEFAULT_MIN_DPI,
) -> dict[str, Any]:
    """Inspect real figure file headers and compute effective DPI at 85 mm / 170 mm column width."""
    clean_rel = _sanitize_rel_path(rel_path)
    span = "double" if str(layout_span or "").strip().lower() == "double" else "single"
    target_mm = NATURE_DOUBLE_COL_MM if span == "double" else NATURE_SINGLE_COL_MM
    required_min_width_px = int(math.ceil(float(min_dpi) * (target_mm / MM_PER_INCH)))

    base_record: dict[str, Any] = {
        "figure_id": str(figure_id or ""),
        "label": str(label or ""),
        "file_path": clean_rel,
        "file_kind": Path(clean_rel).suffix.lstrip(".").lower() if clean_rel else "",
        "layout_span": span,
        "target_width_mm": target_mm,
        "min_required_dpi": int(min_dpi),
        "required_min_width_px": required_min_width_px,
        "exists": False,
        "is_vector": False,
        "width_px": 0,
        "height_px": 0,
        "metadata_dpi": None,
        "metadata_dpi_x": None,
        "metadata_dpi_y": None,
        "metadata_dpi_source": "unavailable",
        "effective_dpi": None,
        "effective_dpi_85mm": None,
        "effective_dpi_170mm": None,
        "sha256": "",
        "status": "missing",
        "warnings": [],
        "notes": [],
    }

    if not cwd or not str(rel_path or "").strip():
        base_record["warnings"].append(f"图件 `{label or clean_rel or figure_id}` 未指定有效相对文件路径。")
        return base_record

    raw_text = str(rel_path).strip()
    cand_path = Path(raw_text)
    if cand_path.is_absolute() or ".." in cand_path.parts:
        base_record["status"] = "invalid"
        base_record["warnings"].append(f"图件路径非法或越界（已拒绝读取）：{clean_rel or label}")
        return base_record

    root_resolved = cwd.expanduser().resolve()
    full_path = (root_resolved / raw_text).resolve()
    if not full_path.is_relative_to(root_resolved):
        base_record["status"] = "invalid"
        base_record["warnings"].append(f"图件路径超出论文工作区范围：{clean_rel}")
        return base_record

    if not full_path.is_file():
        # Try common image extensions when LaTeX \includegraphics omitted extension
        matched = None
        if not full_path.suffix:
            for ext in (".png", ".tif", ".tiff", ".jpg", ".jpeg", ".pdf", ".svg"):
                probe = (root_resolved / f"{raw_text}{ext}").resolve()
                if probe.is_relative_to(root_resolved) and probe.is_file():
                    matched = probe
                    clean_rel = _sanitize_rel_path(probe.relative_to(root_resolved).as_posix())
                    base_record["file_path"] = clean_rel
                    base_record["file_kind"] = ext.lstrip(".")
                    break
        if matched is None:
            base_record["warnings"].append(f"缺失图件文件：{clean_rel}")
            return base_record
        full_path = matched

    raw_bytes = full_path.read_bytes()
    base_record["exists"] = True
    base_record["sha256"] = _sha256_bytes(raw_bytes)
    ext = full_path.suffix.lower()
    base_record["file_kind"] = ext.lstrip(".")

    if ext in VECTOR_EXTS:
        base_record["is_vector"] = True
        if ext == ".svg":
            try:
                root = ET.fromstring(raw_bytes)
                if not root.tag.lower().endswith("svg"):
                    raise ValueError("根节点非 <svg>")
                vb = str(root.attrib.get("viewBox") or "")
                parts = [p for p in re.split(r"[\s,]+", vb.strip()) if p]
                if len(parts) == 4:
                    base_record["width_px"] = int(round(float(parts[2])))
                    base_record["height_px"] = int(round(float(parts[3])))
                base_record["metadata_dpi_source"] = "vector_svg"
                base_record["status"] = "vector_ok"
            except Exception as exc:
                base_record["status"] = "invalid"
                base_record["warnings"].append(f"SVG 图件 `{clean_rel}` 无法解析：{exc}")
        else:
            try:
                reader = PdfReader(str(full_path))
                if not reader.pages:
                    raise ValueError("PDF 无有效页面")
                p0 = reader.pages[0]
                base_record["width_px"] = int(round(float(p0.mediabox.width)))
                base_record["height_px"] = int(round(float(p0.mediabox.height)))
                base_record["metadata_dpi_source"] = "vector_pdf"
                base_record["status"] = "vector_ok"
            except Exception as exc:
                base_record["status"] = "invalid"
                base_record["warnings"].append(f"PDF 矢量图件 `{clean_rel}` 无法解析：{exc}")
        return base_record

    if ext not in RASTER_EXTS:
        base_record["status"] = "invalid"
        base_record["warnings"].append(f"不支持的图件格式 `{ext}`：{clean_rel}")
        return base_record

    png_info = _parse_png_chunks(raw_bytes) if ext == ".png" else {}
    try:
        with Image.open(full_path) as im:
            im.load()
            width_px, height_px = im.size
            pil_dx, pil_dy, pil_src = _extract_pil_dpi(im, ext)
    except Exception as exc:
        base_record["status"] = "invalid"
        base_record["warnings"].append(f"栅格图件 `{clean_rel}` 损坏或无法读取：{exc}")
        return base_record

    if ext == ".png" and png_info.get("width_px"):
        width_px = int(png_info["width_px"])
        height_px = int(png_info["height_px"])

    if png_info.get("dpi_x") is not None and png_info.get("dpi_y") is not None:
        meta_dx = float(png_info["dpi_x"])
        meta_dy = float(png_info["dpi_y"])
        meta_src = str(png_info["dpi_source"])
    else:
        meta_dx = pil_dx
        meta_dy = pil_dy
        meta_src = str(png_info.get("dpi_source") or pil_src) if ext == ".png" and pil_dx is None else pil_src

    meta_dpi = min(meta_dx, meta_dy) if (meta_dx is not None and meta_dy is not None) else None

    eff_85 = round(width_px / (NATURE_SINGLE_COL_MM / MM_PER_INCH), 2) if width_px > 0 else 0.0
    eff_170 = round(width_px / (NATURE_DOUBLE_COL_MM / MM_PER_INCH), 2) if width_px > 0 else 0.0
    eff_target = eff_170 if span == "double" else eff_85

    base_record["width_px"] = int(width_px)
    base_record["height_px"] = int(height_px)
    base_record["metadata_dpi"] = meta_dpi
    base_record["metadata_dpi_x"] = meta_dx
    base_record["metadata_dpi_y"] = meta_dy
    base_record["metadata_dpi_source"] = meta_src
    base_record["effective_dpi"] = eff_target
    base_record["effective_dpi_85mm"] = eff_85
    base_record["effective_dpi_170mm"] = eff_170

    warnings: list[str] = []
    if width_px <= 0 or height_px <= 0:
        base_record["status"] = "invalid"
        warnings.append(f"图件 `{clean_rel}` 像素尺寸无效（{width_px}x{height_px}）。")
        base_record["warnings"] = warnings
        return base_record

    if eff_target < float(min_dpi):
        warnings.append(
            f"图件 `{clean_rel}` 物理像素不足：{width_px}x{height_px} px 在 "
            f"{target_mm:.0f} mm（{'双栏' if span == 'double' else '单栏'}）版宽下有效分辨率仅 "
            f"{eff_target:.1f} DPI，低于 {min_dpi} DPI 标准（需宽度 ≥ {required_min_width_px} px）。"
        )

    if meta_dpi is not None and meta_dpi < float(min_dpi):
        warnings.append(
            f"图件 `{clean_rel}` 图像头物理分辨率元数据为 {meta_dpi:.1f} DPI（来源 {meta_src}），"
            f"低于出版要求的 {min_dpi} DPI。"
        )
    elif meta_dpi is None:
        base_record["notes"].append(
            f"图像未嵌入 DPI 元数据（{meta_src}），已按实测像素宽度 {width_px} px 核算有效 DPI。"
        )

    base_record["warnings"] = warnings
    base_record["status"] = "low_dpi" if warnings else "pass"
    return base_record


def _collect_paper_crystal_ids(paper: dict[str, Any], paper_figures: list[dict[str, Any]]) -> set[str]:
    texts: list[str] = [
        str(paper.get("manuscript_tex") or ""),
        str(paper.get("abstract_notes") or ""),
    ]
    sections = paper.get("sections")
    if isinstance(sections, dict):
        for val in sections.values():
            if isinstance(val, str):
                texts.append(val)
            elif isinstance(val, dict):
                for sub in ("content", "text", "body"):
                    if isinstance(val.get(sub), str):
                        texts.append(val[sub])
    for fig in paper_figures:
        texts.append(str(fig.get("caption") or ""))
    combined = "\n".join(texts)
    found: set[str] = set()
    for m in _CRYSTAL_URI_RE.finditer(combined):
        found.add(m.group(1))
    for m in _CRYSTAL_BARE_ID_RE.finditer(combined):
        found.add(m.group(1))
    return found


def _evaluate_lineage_status(
    project_id: str,
    paper: dict[str, Any],
    paper_figures: list[dict[str, Any]],
    *,
    strict_lineage: bool,
    block_on_paper_stale: bool,
) -> tuple[dict[str, Any], dict[str, Any]]:
    paper_id = str(paper["id"])
    target_ids = {paper_id, *(str(f.get("id") or "") for f in paper_figures if f.get("id"))}
    paper_edges = analysis_lineage.list_lineage_edges_for_targets(project_id, target_ids=target_ids)
    paper_edge_ids = {str(e["id"]) for e in paper_edges}
    referenced_crystals = _collect_paper_crystal_ids(paper, paper_figures)

    all_stale = analysis_lineage.list_stale_lineage(project_id)
    stale_records: list[dict[str, Any]] = []
    paper_stale_records: list[dict[str, Any]] = []

    for edge in all_stale:
        eid = str(edge["id"])
        sk = str(edge.get("source_kind") or "")
        sid = str(edge.get("source_id") or "")
        tid = str(edge.get("target_id") or "")
        affects_paper = (
            eid in paper_edge_ids
            or tid in target_ids
            or (sk == "crystal" and sid in referenced_crystals)
        )
        rec = {
            "edge_id": eid,
            "source_kind": sk,
            "source_id": sid,
            "source_label": _scrub_text(str(edge.get("source_label") or "")),
            "target_kind": str(edge.get("target_kind") or ""),
            "target_id": tid,
            "target_label": _scrub_text(str(edge.get("target_label") or "")),
            "reason": str(edge.get("reason") or "source_hash_changed"),
            "recorded_source_sha256": str(edge.get("recorded_source_sha256") or ""),
            "current_source_sha256": str(edge.get("current_source_sha256") or ""),
            "affects_this_paper": affects_paper,
        }
        stale_records.append(rec)
        if affects_paper:
            paper_stale_records.append(rec)

    if paper_stale_records and block_on_paper_stale:
        severity = "block"
        reasons_desc = ", ".join(
            f"{r['edge_id']}({r['source_kind']}:{r['reason']})"
            for r in paper_stale_records[:5]
        )
        detail = (
            f"检测到 {len(paper_stale_records)} 条直接关联本文图件/结晶/分析的未确认过期血缘边："
            f"{reasons_desc}。请先复核重新生成或确认血缘边后再导出。"
        )
        status_label = "stale_blocking"
    elif stale_records:
        severity = "block" if strict_lineage else "warn"
        detail = (
            f"项目存在 {len(stale_records)} 条未确认的过期（stale）上游血缘依赖"
            f"（其中直接关联本文 {len(paper_stale_records)} 条）。"
        )
        status_label = "stale_blocking" if severity == "block" else "stale_project"
    else:
        severity = "pass"
        detail = (
            f"已核验 {len(paper_edges)} 条本文血缘边及全部项目上游依赖，均处于最新同步状态。"
            if paper_edges
            else "全部项目上下游血缘依赖均处于同步状态。"
        )
        status_label = "clean"

    check_dict = {
        "code": "stale_lineage",
        "category": "lineage",
        "severity": severity,
        "title": "导出前上下游血缘时效闸门",
        "detail": detail,
        "items": stale_records,
    }
    lineage_status = {
        "status": status_label,
        "paper_edge_count": len(paper_edges),
        "stale_count": len(stale_records),
        "paper_stale_count": len(paper_stale_records),
        "stale_edges": stale_records,
    }
    return check_dict, lineage_status


def _collect_export_file_hashes(
    cwd: Path | None,
    paper: dict[str, Any],
    extra_files: dict[str, bytes] | None = None,
) -> dict[str, str]:
    hashes: dict[str, str] = {}
    if cwd and cwd.is_dir():
        root = cwd.expanduser().resolve()
        packed = 0
        for fp in sorted(root.rglob("*")):
            if packed >= _MAX_HASH_WORKSPACE_FILES:
                break
            if fp.is_symlink() or not fp.is_file():
                continue
            try:
                resolved = fp.resolve(strict=True)
            except OSError:
                continue
            if not resolved.is_relative_to(root):
                continue
            rel = resolved.relative_to(root).as_posix()
            if rel.startswith(".") or "/." in rel or "__pycache__" in rel:
                continue
            hashes[rel] = _sha256_bytes(resolved.read_bytes())
            packed += 1

    # Ensure manuscript & bibtex hashes exist even before workspace sync
    tex_text = str(paper.get("manuscript_tex") or "")
    if "main.tex" not in hashes and tex_text.strip():
        hashes["main.tex"] = _sha256_bytes(tex_text.encode("utf-8"))
    bib_text = str(paper.get("references_bib") or "")
    if "references.bib" not in hashes and bib_text.strip():
        hashes["references.bib"] = _sha256_bytes(bib_text.encode("utf-8"))

    if extra_files:
        for rel_name, payload in sorted(extra_files.items()):
            clean_name = _sanitize_rel_path(rel_name)
            if clean_name and isinstance(payload, (bytes, bytearray)):
                hashes[clean_name] = _sha256_bytes(bytes(payload))

    return dict(sorted(hashes.items()))


def serialize_export_audit_manifest(manifest: dict[str, Any]) -> str:
    """Serialize sanitized ``export_audit_manifest.json`` with deterministic formatting."""
    cleaned = sanitize_manifest_value(manifest)
    return json.dumps(cleaned, ensure_ascii=False, indent=2)


def evaluate_export_readiness(
    paper_id: str,
    project_id: str | None = None,
    *,
    export_format: str = "docx",
    min_dpi: int = DEFAULT_MIN_DPI,
    strict_dpi: bool = False,
    strict_lineage: bool = False,
    block_on_paper_stale: bool = True,
    extra_files: dict[str, bytes] | None = None,
) -> dict[str, Any]:
    """Run unified pre-export verification (lineage freshness + 300-DPI physics + quality gate).

    Returns a structured verdict dict containing an embeddable, sanitized
    ``export_audit_manifest`` ready to write as ``export_audit_manifest.json``.
    """
    pid_filter = str(project_id or "").strip()
    paper = storage.get_paper_project(str(paper_id or "").strip())
    if not paper:
        raise LookupError(f"找不到论文项目：{paper_id}")

    paper_project_id = str(paper.get("project_id") or "default")
    if pid_filter and pid_filter != "all" and paper_project_id != pid_filter:
        raise PermissionError("无权跨项目执行其他项目的导出前校验。")

    cwd = Path(paper["cwd"]) if paper.get("cwd") else None
    paper_figures = list(paper.get("figures") or [])
    default_span = "single" if bool(paper.get("two_column", True)) else "double"

    # 1. Run existing 6-check pre-submission quality gate
    qg = quality_gate.run_paper_quality_gate(paper["id"], project_id=paper_project_id)

    # 2. Paper-scoped & project-scoped upstream lineage freshness
    lineage_check, lineage_status = _evaluate_lineage_status(
        paper_project_id,
        paper,
        paper_figures,
        strict_lineage=strict_lineage,
        block_on_paper_stale=block_on_paper_stale,
    )

    # 3. 300-DPI physical resolution audit for all registered & \includegraphics figures
    figure_dpi_checks: list[dict[str, Any]] = []
    inspected_paths: set[str] = set()
    for fig in paper_figures:
        rel_fp = str(fig.get("file_path") or "").strip()
        clean_key = _sanitize_rel_path(rel_fp)
        if clean_key:
            inspected_paths.add(clean_key)
        rec = inspect_figure_physical_dpi(
            cwd,
            rel_fp,
            figure_id=str(fig.get("id") or ""),
            label=str(fig.get("label") or ""),
            layout_span=str(fig.get("layout_span") or default_span),
            min_dpi=min_dpi,
        )
        figure_dpi_checks.append(rec)

    # Also check \includegraphics references in manuscript_tex not already registered in paper_figures
    manuscript_tex = str(paper.get("manuscript_tex") or "")
    for idx, m in enumerate(_INCLUDEGRAPHICS_RE.finditer(manuscript_tex), start=1):
        inc_path = m.group(1).strip()
        clean_inc = _sanitize_rel_path(inc_path)
        if not inc_path or clean_inc in inspected_paths:
            continue
        # Match stem if extension was omitted
        if any(p.rsplit(".", 1)[0] == clean_inc for p in inspected_paths):
            continue
        inspected_paths.add(clean_inc)
        rec = inspect_figure_physical_dpi(
            cwd,
            inc_path,
            figure_id=f"tex_include_{idx}",
            label=clean_inc,
            layout_span=default_span,
            min_dpi=min_dpi,
        )
        figure_dpi_checks.append(rec)

    missing_figs = [f for f in figure_dpi_checks if f["status"] in {"missing", "invalid"}]
    low_dpi_figs = [f for f in figure_dpi_checks if f["status"] == "low_dpi"]

    if missing_figs:
        dpi_severity = "block"
        dpi_detail = (
            f"检测到 {len(missing_figs)} 个缺失或损坏图件文件"
            + (f"，另有 {len(low_dpi_figs)} 个低分辨率图件（< {min_dpi} DPI）。" if low_dpi_figs else "。")
        )
    elif low_dpi_figs:
        dpi_severity = "block" if strict_dpi else "warn"
        dpi_detail = (
            f"检测到 {len(low_dpi_figs)} 个图件物理分辨率或图像头元数据低于 {min_dpi} DPI："
            + "; ".join(f"{f['file_path']} ({f['effective_dpi']} DPI)" for f in low_dpi_figs[:4])
        )
    else:
        dpi_severity = "pass"
        dpi_detail = (
            f"已核验 {len(figure_dpi_checks)} 个图件真实图像头与版宽物理 DPI，均满足 ≥ {min_dpi} DPI 或矢量要求。"
            if figure_dpi_checks
            else "文稿暂未关联需校验分辨率的图件。"
        )

    dpi_check = {
        "code": "figure_dpi",
        "category": "figures",
        "severity": dpi_severity,
        "title": f"图件 {min_dpi}-DPI 物理分辨率核验",
        "detail": dpi_detail,
        "items": [f for f in figure_dpi_checks if f["warnings"]],
    }

    # 4. Merge checks (replacing generic project stale_lineage with paper-aware lineage_check)
    merged_checks: list[dict[str, Any]] = []
    for chk in qg["checks"]:
        if chk["code"] == "stale_lineage":
            merged_checks.append(lineage_check)
        else:
            merged_checks.append(chk)
    merged_checks.append(dpi_check)

    passed = sum(1 for c in merged_checks if c["severity"] == "pass")
    warnings = sum(1 for c in merged_checks if c["severity"] == "warn")
    blockers = sum(1 for c in merged_checks if c["severity"] == "block")
    verdict = "block" if blockers > 0 else ("warn" if warnings > 0 else "pass")

    # Full library count without legacy 500-row hard cap
    all_library_papers = pdf_citations_jobs.list_all_project_papers(paper_project_id)
    file_hashes = _collect_export_file_hashes(cwd, paper, extra_files=extra_files)
    generated_at = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    raw_manifest: dict[str, Any] = {
        "format": "probelab-export-audit-manifest",
        "schema_version": 1,
        "generated_at": generated_at,
        "paper_id": str(paper["id"]),
        "project_id": paper_project_id,
        "paper_title": str(paper.get("title") or ""),
        "export_format": str(export_format or "docx").strip().lower(),
        "verdict": verdict,
        "ready_for_export": verdict != "block",
        "summary": {
            "passed": passed,
            "warnings": warnings,
            "blockers": blockers,
        },
        "library_paper_count": len(all_library_papers),
        "figure_dpi_checks": figure_dpi_checks,
        "lineage_status": lineage_status,
        "quality_gate_summary": {
            "verdict": qg["verdict"],
            "summary": qg["summary"],
            "checks": [
                {
                    "code": c["code"],
                    "category": c["category"],
                    "severity": c["severity"],
                    "title": c["title"],
                    "detail": c["detail"],
                    "issue_count": len(c.get("items") or []),
                }
                for c in merged_checks
            ],
        },
        "file_hashes": file_hashes,
    }
    export_audit_manifest = sanitize_manifest_value(raw_manifest)

    return {
        "paper_id": str(paper["id"]),
        "project_id": paper_project_id,
        "export_format": str(export_format or "docx").strip().lower(),
        "verdict": verdict,
        "ready_for_export": verdict != "block",
        "summary": {
            "passed": passed,
            "warnings": warnings,
            "blockers": blockers,
        },
        "checks": merged_checks,
        "figure_dpi_checks": figure_dpi_checks,
        "lineage_status": lineage_status,
        "quality_gate": qg,
        "export_audit_manifest": export_audit_manifest,
        "export_audit_manifest_json": serialize_export_audit_manifest(export_audit_manifest),
    }
