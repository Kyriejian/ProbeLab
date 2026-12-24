"""Paper Preparation Studio 2.0: venue catalog, Figure Asset Manager,
privacy-shielded multimodal vision reading, joint LaTeX drafting, and submission export."""
from __future__ import annotations

import base64
import csv
import io
import json
import re
import shutil
import statistics
import subprocess
import zipfile
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from defusedxml import ElementTree as ET
from PIL import Image
from pypdf import PdfReader

from .. import storage
from ..config import load_config, resolve_model_profile
from .llm_client import complete_chat
from .privacy import PrivacyBlockedError, is_local_url

DISCIPLINES = [
    "All disciplines",
    "Computer Science",
    "Medicine & Life Sciences",
    "Physics & Chemistry",
    "Electronics & Communications",
    "Energy & Environment",
    "Economics & Finance",
    "Earth & Meteorological Sciences",
]

ALLOWED_FIGURE_EXTS = {".png", ".jpg", ".jpeg", ".webp", ".svg", ".pdf", ".tif", ".tiff"}
ALLOWED_DATA_EXTS = {".csv", ".tsv"}

BUILTIN_VENUES: list[dict[str, Any]] = [
    {
        "id": "acl-2027-arr",
        "short_name": "ACL 2027 (ARR)",
        "name": "Annual Meeting of the Association for Computational Linguistics",
        "discipline": "Computer Science",
        "deadline_iso": "2027-01-04T23:59:00Z",
        "deadline_label": "Jan 4, 2027 · 23:59 AoE (ARR)",
        "template_format": "acl-latex",
        "columns": 2,
        "page_limit": "8 pages + unlimited refs",
        "url": "https://aclrollingreview.org/",
        "notes": "Two-column ACL style; anonymous submission; Limitations & Ethics sections required.",
    },
    {
        "id": "neurips-2027",
        "short_name": "NeurIPS 2027",
        "name": "Conference on Neural Information Processing Systems",
        "discipline": "Computer Science",
        "deadline_iso": "2027-05-15T23:59:00Z",
        "deadline_label": "May 15, 2027 · 23:59 AoE (Est.)",
        "template_format": "neurips-latex",
        "columns": 1,
        "page_limit": "9 pages + checklist & refs",
        "url": "https://neurips.cc/",
        "notes": "Single-column NeurIPS style; mandatory Paper Checklist & Broader Impact discussion.",
    },
    {
        "id": "icml-2027",
        "short_name": "ICML 2027",
        "name": "International Conference on Machine Learning",
        "discipline": "Computer Science",
        "deadline_iso": "2027-01-30T23:59:00Z",
        "deadline_label": "Jan 30, 2027 · 23:59 AoE (Est.)",
        "template_format": "icml-latex",
        "columns": 2,
        "page_limit": "8 pages + impact & refs",
        "url": "https://icml.cc/",
        "notes": "Two-column ICML style; mandatory Impact Statement.",
    },
    {
        "id": "cvpr-2027",
        "short_name": "CVPR 2027",
        "name": "IEEE/CVF Conference on Computer Vision and Pattern Recognition",
        "discipline": "Computer Science",
        "deadline_iso": "2026-11-15T23:59:00Z",
        "deadline_label": "Nov 15 · 23:59 AoE (Annual)",
        "template_format": "cvpr-latex",
        "columns": 2,
        "page_limit": "8 pages + refs",
        "url": "https://cvpr.thecvf.com/",
        "notes": "Two-column CVPR style; crisp vector/high-DPI multi-panel visual comparisons expected.",
    },
    {
        "id": "iclr-2027",
        "short_name": "ICLR 2027",
        "name": "International Conference on Learning Representations",
        "discipline": "Computer Science",
        "deadline_iso": "2026-10-01T23:59:00Z",
        "deadline_label": "Oct 1 · OpenReview (Annual)",
        "template_format": "iclr-latex",
        "columns": 1,
        "page_limit": "10 pages + ethics/repro & refs",
        "url": "https://iclr.cc/",
        "notes": "Single-column ICLR style; optional Reproducibility & Ethics Statements encouraged.",
    },
    {
        "id": "nature-methods",
        "short_name": "Nature Methods",
        "name": "Nature Methods — Research Article",
        "discipline": "Medicine & Life Sciences",
        "deadline_iso": "",
        "deadline_label": "Rolling Submission",
        "template_format": "nature-latex",
        "columns": 2,
        "page_limit": "~3,500 words + Methods",
        "url": "https://www.nature.com/nmeth/",
        "notes": "Structured Abstract (<=150 words), Main, Online Methods, Reporting Summary, Code Availability.",
    },
    {
        "id": "nature-main",
        "short_name": "Nature / Science",
        "name": "Nature / Science — Research Article",
        "discipline": "Medicine & Life Sciences",
        "deadline_iso": "",
        "deadline_label": "Rolling Submission",
        "template_format": "nature-latex",
        "columns": 2,
        "page_limit": "4-6 display items + Extended Data",
        "url": "https://www.nature.com/",
        "notes": "Multi-panel high-impact main figures (a/b/c/d) with self-contained legends and exact n/p-values.",
    },
    {
        "id": "aime-2027",
        "short_name": "AIME 2027",
        "name": "International Conference on Artificial Intelligence in Medicine",
        "discipline": "Medicine & Life Sciences",
        "deadline_iso": "2027-02-15T23:59:00Z",
        "deadline_label": "Feb 15, 2027 · Springer LNCS",
        "template_format": "lncs-latex",
        "columns": 1,
        "page_limit": "10 pages LNCS",
        "url": "https://aime27.aimedicine.info/",
        "notes": "Springer LNCS format; clinical validation & reproducibility highlighted.",
    },
    {
        "id": "bicob-2027",
        "short_name": "BICOB 2027",
        "name": "International Conference on Bioinformatics and Computational Biology",
        "discipline": "Medicine & Life Sciences",
        "deadline_iso": "2027-01-25T23:59:00Z",
        "deadline_label": "Jan 25, 2027 · EasyChair",
        "template_format": "ieee-latex",
        "columns": 2,
        "page_limit": "6-8 pages",
        "url": "https://www.isca-hq.org/",
        "notes": "Bioinformatics algorithms, omics data analysis, structural biology.",
    },
    {
        "id": "jacs-2027",
        "short_name": "JACS",
        "name": "Journal of the American Chemical Society",
        "discipline": "Physics & Chemistry",
        "deadline_iso": "",
        "deadline_label": "Rolling Submission",
        "template_format": "acs-latex",
        "columns": 2,
        "page_limit": "Article / Communication",
        "url": "https://pubs.acs.org/journal/jacsat",
        "notes": "ACS achemso two-column template; TOC graphic (3.25 x 1.75 in) and SI verification required.",
    },
    {
        "id": "prl-2027",
        "short_name": "PRL (APS)",
        "name": "Physical Review Letters (REVTeX 4.2)",
        "discipline": "Physics & Chemistry",
        "deadline_iso": "",
        "deadline_label": "Rolling Submission",
        "template_format": "revtex-latex",
        "columns": 2,
        "page_limit": "3,750 words (incl. figures)",
        "url": "https://journals.aps.org/prl/",
        "notes": "Two-column APS REVTeX 4.2; concise high-density physical findings & error bars.",
    },
    {
        "id": "cpe-powereng-2027",
        "short_name": "CPE-POWERENG 2027",
        "name": "IEEE International Conference on Compatibility, Power Electronics and Power Engineering",
        "discipline": "Energy & Environment",
        "deadline_iso": "2027-02-20T23:59:00Z",
        "deadline_label": "Feb 20, 2027 · IEEE",
        "template_format": "ieee-latex",
        "columns": 2,
        "page_limit": "6 pages IEEE two-column",
        "url": "https://ieee-ies.org/",
        "notes": "IEEE conference two-column format.",
    },
    {
        "id": "ieee-tsp",
        "short_name": "IEEE TSP",
        "name": "IEEE Transactions on Signal Processing",
        "discipline": "Electronics & Communications",
        "deadline_iso": "",
        "deadline_label": "Rolling Submission",
        "template_format": "ieee-latex",
        "columns": 2,
        "page_limit": "13 pages double-column",
        "url": "https://signalprocessingsociety.org/",
        "notes": "IEEEtran journal class; rigorous theoretical proofs and numerical experiments.",
    },
    {
        "id": "jfe-2027",
        "short_name": "JFE",
        "name": "Journal of Financial Economics",
        "discipline": "Economics & Finance",
        "deadline_iso": "",
        "deadline_label": "Rolling Submission",
        "template_format": "elsevier-latex",
        "columns": 1,
        "page_limit": "Standard Article",
        "url": "https://www.sciencedirect.com/journal/journal-of-financial-economics",
        "notes": "Elsevier elsarticle; empirical robustness tables and replication package.",
    },
    {
        "id": "grl-2027",
        "short_name": "GRL (AGU)",
        "name": "Geophysical Research Letters",
        "discipline": "Earth & Meteorological Sciences",
        "deadline_iso": "",
        "deadline_label": "Rolling Submission",
        "template_format": "agu-latex",
        "columns": 2,
        "page_limit": "12 publication units",
        "url": "https://agupubs.onlinelibrary.wiley.com/",
        "notes": "AGU template; Plain Language Summary and Key Points required.",
    },
]


def _days_left(deadline_iso: str) -> int | None:
    if not deadline_iso:
        return None
    try:
        dt = datetime.fromisoformat(deadline_iso.replace("Z", "+00:00"))
        delta = dt - datetime.now(timezone.utc)
        return max(0, int(delta.total_seconds() // 86400))
    except Exception:
        return None


def is_venue_two_column(venue: dict[str, Any] | None) -> bool:
    if not venue:
        return True
    if "columns" in venue:
        return int(venue["columns"]) >= 2
    fmt = str(venue.get("template_format") or "").lower()
    notes = str(venue.get("notes") or "").lower()
    return any(k in fmt for k in ("acl", "ieee", "icml", "cvpr", "acs", "revtex", "nature")) or "two" in notes or "double" in notes


def list_venues(discipline: str = "All disciplines", query: str = "") -> list[dict[str, Any]]:
    combined = [dict(v) for v in BUILTIN_VENUES] + storage.list_custom_venues()
    q = query.strip().lower()
    results = []
    for v in combined:
        if "columns" not in v:
            v["columns"] = 2 if is_venue_two_column(v) else 1
        if discipline and discipline != "All disciplines" and v.get("discipline") != discipline:
            continue
        if q and q not in f"{v.get('short_name','')} {v.get('name','')} {v.get('discipline','')} {v.get('notes','')}".lower():
            continue
        v["days_left"] = _days_left(str(v.get("deadline_iso") or ""))
        results.append(v)
    return results


def get_venue(venue_id: str) -> dict[str, Any] | None:
    for v in list_venues():
        if v["id"] == venue_id:
            return v
    return None


def slugify_figure_label(name: str, existing: set[str]) -> str:
    stem = Path(name).stem.lower()
    slug = re.sub(r"[^a-z0-9]+", "_", stem).strip("_")[:28] or "panel"
    cand = f"fig:{slug}"
    if cand not in existing:
        return cand
    idx = 2
    while f"{cand}_{idx}" in existing:
        idx += 1
    return f"{cand}_{idx}"


def inspect_figure_file(cwd: Path, rel_path: str) -> dict[str, Any]:
    """Inspect PNG/JPG/WEBP/SVG/PDF/TIFF metadata, extract text hints, and build PNG preview for TIFF."""
    full = (cwd / rel_path).resolve()
    ext = full.suffix.lower()
    kind = ext.lstrip(".")
    width_px = 0
    height_px = 0
    dpi = 0
    preview_path = rel_path
    text_hints: list[str] = []

    if ext in {".png", ".jpg", ".jpeg", ".webp", ".tif", ".tiff"}:
        with Image.open(full) as im:
            width_px, height_px = im.size
            raw_dpi = im.info.get("dpi")
            if isinstance(raw_dpi, tuple) and raw_dpi:
                try:
                    dpi = int(round(float(raw_dpi[0])))
                except Exception:
                    dpi = 0
            if ext in {".tif", ".tiff"}:
                prev_name = f".preview_{full.stem}.png"
                prev_full = full.parent / prev_name
                rgb = im.convert("RGBA" if im.mode in {"RGBA", "LA", "P"} else "RGB")
                rgb.thumbnail((1800, 1800))
                rgb.save(prev_full, format="PNG")
                preview_path = prev_full.relative_to(cwd.resolve()).as_posix()
    elif ext == ".svg":
        try:
            root = ET.parse(str(full)).getroot()
            vb = root.attrib.get("viewBox") or ""
            parts = [p for p in re.split(r"[\s,]+", vb.strip()) if p]
            if len(parts) == 4:
                width_px = int(float(parts[2]))
                height_px = int(float(parts[3]))
            for elem in root.iter():
                if elem.tag.endswith("text") or elem.tag.endswith("tspan"):
                    txt = (elem.text or "").strip()
                    if txt and len(txt) <= 80 and txt not in text_hints:
                        text_hints.append(txt)
                        if len(text_hints) >= 25:
                            break
        except Exception:
            pass
        dpi = 600  # Vector
    elif ext == ".pdf":
        try:
            reader = PdfReader(str(full))
            if reader.pages:
                p0 = reader.pages[0]
                width_px = int(round(float(p0.mediabox.width) * 2))
                height_px = int(round(float(p0.mediabox.height) * 2))
                extracted = (p0.extract_text() or "").strip()
                if extracted:
                    text_hints = [ln.strip()[:100] for ln in extracted.splitlines() if ln.strip()][:20]
        except Exception:
            pass
        dpi = 600  # Vector

    return {
        "file_kind": kind,
        "width_px": width_px,
        "height_px": height_px,
        "dpi": dpi,
        "preview_path": preview_path,
        "text_hints": text_hints,
    }


def extract_csv_ground_truth(file_path: Path) -> dict[str, Any]:
    """Parse raw experimental CSV/TSV into column stats and ground-truth numerical values."""
    text = file_path.read_text(encoding="utf-8", errors="replace")
    delim = "\t" if file_path.suffix.lower() == ".tsv" else ","
    reader = csv.reader(io.StringIO(text), delimiter=delim)
    rows = [r for r in reader if any(cell.strip() for cell in r)]
    if not rows:
        return {"row_count": 0, "columns": [], "sample_rows": [], "ground_truth_numbers": []}

    headers = [h.strip() or f"col_{i+1}" for i, h in enumerate(rows[0])]
    data_rows = rows[1:]
    col_values: list[list[float]] = [[] for _ in headers]
    all_nums: list[float] = []
    seen_nums: set[float] = set()

    for r in data_rows[:2000]:
        for idx, cell in enumerate(r[: len(headers)]):
            s = cell.strip().replace(",", "").rstrip("%")
            try:
                v = float(s)
                col_values[idx].append(v)
                rv = round(v, 6)
                if rv not in seen_nums and len(all_nums) < 800:
                    seen_nums.add(rv)
                    all_nums.append(rv)
            except ValueError:
                pass

    columns_summary: list[dict[str, Any]] = []
    derived_nums: list[float] = []
    seen_derived: set[float] = set()
    for idx, name in enumerate(headers):
        vals = col_values[idx]
        if vals:
            mean_v = round(statistics.mean(vals), 4)
            std_v = round(statistics.stdev(vals), 4) if len(vals) >= 2 else 0.0
            med_v = round(statistics.median(vals), 4)
            min_v = round(min(vals), 4)
            max_v = round(max(vals), 4)
            for sv in (mean_v, std_v, med_v, min_v, max_v):
                if sv not in seen_nums:
                    seen_nums.add(sv)
                    all_nums.append(sv)
            # Compute mathematically grounded pairwise deltas & ratios for compact benchmark tables
            if 2 <= len(vals) <= 25:
                for i_a in range(len(vals)):
                    for i_b in range(i_a + 1, len(vals)):
                        va, vb = vals[i_a], vals[i_b]
                        for cand in (
                            abs(va - vb),
                            (abs(va - vb) / abs(vb) * 100.0) if abs(vb) > 1e-9 else None,
                            (abs(va - vb) / abs(va) * 100.0) if abs(va) > 1e-9 else None,
                            (max(abs(va), abs(vb)) / min(abs(va), abs(vb))) if min(abs(va), abs(vb)) > 1e-9 else None,
                        ):
                            if cand is not None:
                                rc = round(cand, 4)
                                if rc not in seen_derived and len(derived_nums) < 400:
                                    seen_derived.add(rc)
                                    derived_nums.append(rc)
            columns_summary.append(
                {
                    "name": name,
                    "numeric": True,
                    "n": len(vals),
                    "min": min_v,
                    "median": med_v,
                    "mean": mean_v,
                    "std": std_v,
                    "max": max_v,
                }
            )
        else:
            uniq = list(dict.fromkeys(r[idx].strip() for r in data_rows[:200] if idx < len(r) and r[idx].strip()))
            columns_summary.append(
                {
                    "name": name,
                    "numeric": False,
                    "n": len(data_rows),
                    "categories": uniq[:8],
                }
            )

    return {
        "file_name": file_path.name,
        "row_count": len(data_rows),
        "columns": columns_summary,
        "sample_rows": [dict(zip(headers, r)) for r in data_rows[:6]],
        "ground_truth_numbers": all_nums[:800],
        "derived_numbers": derived_nums[:400],
    }


def _tex_safe(text: str) -> str:
    from .literature import _escape_tex
    return _escape_tex(str(text or ""))


def build_figure_latex(fig: dict[str, Any], two_column: bool = True) -> str:
    """Generate publication-grade LaTeX figure environment with subfigure legend & double-column adaptation."""
    span = str(fig.get("layout_span") or "single")
    env = "figure*" if (two_column and span == "double") else "figure"
    default_w = r"0.92\textwidth" if env == "figure*" else r"0.96\linewidth"
    width_spec = str(fig.get("width_spec") or default_w)
    if env == "figure*" and r"\linewidth" in width_spec:
        width_spec = r"0.92\textwidth"
    elif env == "figure" and r"\textwidth" in width_spec and two_column:
        width_spec = r"0.96\linewidth"

    file_ref = str(fig.get("file_path") or "")
    # For TIFF in LaTeX, point to the PNG preview sidecar so pdflatex compiles cleanly!
    if file_ref.lower().endswith((".tif", ".tiff")) and fig.get("preview_path"):
        file_ref = str(fig["preview_path"])

    caption_base = str(fig.get("caption") or "").strip() or str(fig.get("title") or f"Experimental result {fig.get('order_index', 1)}")
    subfigs = fig.get("subfigures") or []
    panel_parts = []
    for sf in subfigs:
        p = str(sf.get("panel") or "").strip()
        pt = str(sf.get("title") or "").strip()
        pf = str(sf.get("finding") or "").strip()
        if p and (pt or pf):
            desc = f"{pt}: {pf}" if (pt and pf) else (pt or pf)
            panel_parts.append(f"\\textbf{{({p})}} {_tex_safe(desc)}")

    full_caption = _tex_safe(caption_base)
    if panel_parts and not any(f"({sf.get('panel')})" in caption_base for sf in subfigs if sf.get("panel")):
        sep = " " if full_caption.endswith((".", "。", "!", "?")) else ". "
        full_caption = f"{full_caption}{sep}{'; '.join(panel_parts)}."

    label = str(fig.get("label") or f"fig:item_{fig.get('order_index', 1)}")
    return (
        f"\\begin{{{env}}}[t]\n"
        f"  \\centering\n"
        f"  \\includegraphics[width={width_spec}]{{{file_ref}}}\n"
        f"  \\caption{{{full_caption}}}\n"
        f"  \\label{{{label}}}\n"
        f"\\end{{{env}}}"
    )


def build_latex_skeleton(
    venue: dict[str, Any],
    title: str,
    *,
    authors: str = "Anonymous Submission",
    abstract_notes: str = "",
    figures: list[dict[str, Any]] | None = None,
    two_column: bool | None = None,
) -> str:
    clean_title = _tex_safe(title)
    clean_authors = _tex_safe(authors or "Anonymous Submission")
    v = {key: " ".join(value.splitlines()) if isinstance(value, str) else value for key, value in venue.items()}
    is_two = is_venue_two_column(v) if two_column is None else bool(two_column)
    doc_class = r"\documentclass[11pt,twocolumn]{article}" if is_two else r"\documentclass[11pt]{article}"

    fig_blocks = ""
    results_prose = "% Datasets, baselines, metrics, main results table, and quantitative discussion.\n"
    if figures:
        blocks = [build_figure_latex(f, two_column=is_two) for f in figures]
        fig_blocks = "\n\n" + "\n\n".join(blocks) + "\n"
        prose_lines = []
        for f in figures:
            lbl = f["label"]
            ord_i = f.get("order_index", 1)
            findings = [str(x).strip() for x in (f.get("key_findings") or []) if str(x).strip()]
            summary = " ".join(findings) if findings else (f.get("caption") or f.get("title") or f"experimental evaluation in Fig. {ord_i}")
            prose_lines.append(f"As shown in Figure~\\ref{{{lbl}}}, {_tex_safe(summary)}")
        results_prose = "\n\n".join(prose_lines) + "\n"

    abstract_body = (
        _tex_safe(abstract_notes)
        if abstract_notes.strip()
        else "% Concise summary of problem, method, key quantitative results, and significance."
    )

    return f"""{doc_class}
\\usepackage[utf8]{{inputenc}}
\\usepackage{{amsmath,amssymb,graphicx,booktabs,hyperref,microtype}}
\\usepackage[margin=0.9in]{{geometry}}

% Target Venue: {v.get('short_name')} — {v.get('name')}
% Layout: {'Two-Column' if is_two else 'Single-Column'} | Page Limit: {v.get('page_limit', 'Standard')}
% Notes: {v.get('notes', '')}

\\title{{{clean_title}}}
\\author{{{clean_authors}}}
\\date{{}}

\\begin{{document}}
\\maketitle

\\begin{{abstract}}
{abstract_body}
\\end{{abstract}}

\\section{{Introduction}}
% Motivation, gap in prior work, and main contributions.

\\section{{Related Work}}
% Structured comparison with verified citations.

\\section{{Methodology}}
% Formal problem setup, equations, and algorithmic details.

\\section{{Results and Discussion}}
{results_prose}{fig_blocks}
\\section{{Limitations and Ethics}}
% Honest scope boundaries, reproducibility notes, and broader impact.

\\section{{Conclusion}}
% Summary of findings and future directions.

\\bibliographystyle{{plain}}
\\bibliography{{references}}
\\end{{document}}
"""


def sync_tex_metadata(
    tex: str,
    *,
    title: str | None = None,
    authors: str | None = None,
    two_column: bool | None = None,
) -> str:
    """Keep \\documentclass, \\title{}, and \\author{} aligned in main.tex without touching body text."""
    out = tex or ""
    if two_column is not None:
        want_cls = r"\documentclass[11pt,twocolumn]{article}" if two_column else r"\documentclass[11pt]{article}"
        out = re.sub(r"\\documentclass(?:\[[^\]]*\])?\{article\}", lambda _: want_cls, out, count=1)
    if title is not None:
        safe_t = _tex_safe(title)
        out = re.sub(r"\\title\{[^}]*\}", lambda _: f"\\title{{{safe_t}}}", out, count=1)
    if authors is not None:
        safe_a = _tex_safe(authors)
        out = re.sub(r"\\author\{[^}]*\}", lambda _: f"\\author{{{safe_a}}}", out, count=1)
    return out


def rename_figure_label_in_tex(tex: str, old_label: str, new_label: str) -> str:
    """Propagate a renamed figure label across \\label and \\ref/\\autoref/\\cref in main.tex."""
    if not tex or not old_label or not new_label or old_label == new_label:
        return tex
    pat = re.compile(rf"(\\(?:label|ref|autoref|cref|Cref|eqref)\{{){re.escape(old_label)}(\}})")
    return pat.sub(lambda m: f"{m.group(1)}{new_label}{m.group(2)}", tex)


def cleanup_figure_files(cwd_str: str, candidate_paths: list[str], keep_paths: set[str]) -> None:
    """Safely delete unreferenced figure/preview/CSV files inside a manuscript workspace."""
    if not cwd_str:
        return
    root = Path(cwd_str).resolve()
    for rel in candidate_paths:
        if not rel or rel in keep_paths:
            continue
        try:
            target = (root / rel).resolve()
            target.relative_to(root)
            if target.is_file():
                target.unlink(missing_ok=True)
        except Exception:
            continue


def cleanup_paper_directory(cwd_str: str) -> None:
    """Remove a deleted manuscript's directory if it resides safely inside WORKSPACES_DIR."""
    from ..config import WORKSPACES_DIR

    if not cwd_str:
        return
    try:
        target = Path(cwd_str).resolve()
        ws_root = WORKSPACES_DIR.resolve()
        target.relative_to(ws_root)
        if target.is_dir() and "paper_studio" in target.parts:
            shutil.rmtree(target, ignore_errors=True)
    except Exception:
        pass


def sync_paper_to_conversation(paper: dict[str, Any], conv_cwd: Path) -> list[str]:
    """Copy manuscript main.tex, references.bib, figures/*, and data/* into <conv_cwd>/paper/."""
    sync_paper_workspace_files(paper)
    src = Path(paper["cwd"]).resolve()
    dst = (conv_cwd.resolve() / "paper")
    dst.mkdir(parents=True, exist_ok=True)
    copied: list[str] = []
    for fname in ("main.tex", "references.bib", "paper_manifest.json"):
        fp = src / fname
        if fp.is_file():
            shutil.copy2(fp, dst / fname)
            copied.append(f"paper/{fname}")
    for sub in ("figures", "data"):
        sdir = src / sub
        if sdir.is_dir():
            ddir = dst / sub
            ddir.mkdir(parents=True, exist_ok=True)
            for item in sdir.rglob("*"):
                if item.is_file():
                    rel = item.relative_to(sdir)
                    out_p = ddir / rel
                    out_p.parent.mkdir(parents=True, exist_ok=True)
                    shutil.copy2(item, out_p)
                    copied.append(f"paper/{sub}/{rel.as_posix()}")
    return copied


def sync_paper_workspace_files(paper: dict[str, Any]) -> None:
    """Keep local disk workspace (main.tex, references.bib, paper_manifest.json) in sync with SQLite."""
    cwd_str = str(paper.get("cwd") or "")
    if not cwd_str:
        return
    cwd = Path(cwd_str)
    cwd.mkdir(parents=True, exist_ok=True)
    (cwd / "figures").mkdir(parents=True, exist_ok=True)
    (cwd / "data").mkdir(parents=True, exist_ok=True)
    (cwd / "main.tex").write_text(str(paper.get("manuscript_tex") or ""), encoding="utf-8")
    (cwd / "references.bib").write_text(str(paper.get("references_bib") or ""), encoding="utf-8")
    manifest = {
        "id": paper["id"],
        "title": paper["title"],
        "venue_id": paper["venue_id"],
        "two_column": paper["two_column"],
        "figures": [
            {
                "order": f["order_index"],
                "label": f["label"],
                "title": f["title"],
                "file_path": f["file_path"],
                "layout_span": f["layout_span"],
                "subfigures": f["subfigures"],
                "caption": f["caption"],
                "key_findings": f["key_findings"],
                "data_file_path": f["data_file_path"],
            }
            for f in paper.get("figures") or []
        ],
    }
    (cwd / "paper_manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding="utf-8")


def _encode_figure_for_vision(cwd: Path, fig: dict[str, Any]) -> tuple[str, str] | None:
    """Encode raster figure (or TIFF PNG preview) as a clean <=1600px JPEG/PNG base64 data URI."""
    rel = str(fig.get("preview_path") or fig.get("file_path") or "")
    if not rel:
        return None
    full = (cwd / rel).resolve()
    if not full.is_file() or full.suffix.lower() not in {".png", ".jpg", ".jpeg", ".webp"}:
        return None
    with Image.open(full) as im:
        img = im.convert("RGB")
        img.thumbnail((1600, 1600))
        buf = io.BytesIO()
        img.save(buf, format="PNG", optimize=True)
        b64 = base64.b64encode(buf.getvalue()).decode("ascii")
        return f"data:image/png;base64,{b64}", "image/png"


async def analyze_figure_with_vision(
    paper: dict[str, Any],
    fig: dict[str, Any],
    *,
    model_profile_id: str = "",
    custom_prompt: str = "",
) -> dict[str, Any]:
    """Read an experimental figure with a Vision LLM (Privacy-Shield protected) or deterministic FDV fallback."""
    cwd = Path(paper["cwd"])
    cfg = load_config()
    pair = resolve_model_profile(cfg, model_profile_id) if model_profile_id and model_profile_id != "primary" else None
    chat_cfg = pair[0] if pair else cfg.chat
    model_label = pair[1] if pair else (chat_cfg.model or "offline-fdv")

    ds = fig.get("data_summary") or {}
    cols_text = "\n".join(
        f"- {c['name']}: n={c.get('n')}, min={c.get('min')}, median={c.get('median')}, mean={c.get('mean')} ± {c.get('std')}, max={c.get('max')}"
        if c.get("numeric")
        else f"- {c['name']}: categories={c.get('categories', [])}"
        for c in (ds.get("columns") or [])[:12]
    )

    # Deterministic fallback report (always available even offline / for SVG/PDF or without API key)
    def _deterministic_fdv(note: str = "") -> dict[str, Any]:
        findings: list[str] = []
        for c in (ds.get("columns") or [])[:5]:
            if c.get("numeric"):
                findings.append(
                    f"{c['name']} 范围为 {c['min']}–{c['max']}（均值 {c['mean']} ± {c['std']}，n={c['n']}）。"
                )
        if not findings:
            findings.append(
                f"图件尺寸 {fig.get('width_px', 0)}×{fig.get('height_px', 0)} px（{fig.get('file_kind', '').upper()}），建议补充原始 CSV 或配置视觉模型提取定量趋势。"
            )
        caption_draft = (
            f"{fig.get('title') or fig.get('label')}. "
            + (" ".join(findings[:2]) if ds.get("columns") else "Experimental measurements across evaluated conditions.")
        )
        quality_warnings = []
        if fig.get("file_kind") in {"png", "jpg", "jpeg"} and 0 < int(fig.get("width_px") or 0) < 900:
            quality_warnings.append("横向像素低于 900px，投稿建议提升至 >= 300 DPI 或 SVG/PDF 矢量格式。")
        return {
            "mode": "deterministic_fdv",
            "model": "local-metadata-and-csv",
            "chart_type": fig.get("file_kind", "figure").upper(),
            "axes_and_units": [c["name"] for c in (ds.get("columns") or [])[:6]],
            "panels": fig.get("subfigures") or [],
            "key_trends": findings,
            "quantitative_findings": findings,
            "suggested_caption": caption_draft,
            "quality_warnings": quality_warnings,
            "note": note,
            "privacy_report": {"mode": cfg.privacy.mode, "is_local": True, "total_masked": 0},
        }

    if not chat_cfg.api_key.strip() and not is_local_url(chat_cfg.base_url):
        return _deterministic_fdv("未配置对话/视觉模型密钥，已基于本地图像元数据与关联 CSV 生成结构化图件描述（FDV）。")

    encoded = _encode_figure_for_vision(cwd, fig)
    text_prompt = (
        "你是顶刊科研视觉读图专家（Formal Description of Visualization, FDV）。\n"
        f"请仔细分析实验数据图「Fig. {fig['order_index']} ({fig['label']}) · {fig.get('title') or fig['file_path']}」。\n"
        + (f"【已绑定原始 CSV 统计真相（务必严格对齐，不可臆造数值）】\n{cols_text}\n\n" if cols_text else "")
        + (f"【作者补充说明】\n{custom_prompt.strip()}\n\n" if custom_prompt.strip() else "")
        + "请严格返回 JSON 对象（不要多余说明文字）：\n"
        "{\n"
        '  "chart_type": "折线图 / 柱状图 / 散点图 / 热图 / 显微图 / 多面板复合图等",\n'
        '  "axes_and_units": ["X 轴名称与单位", "Y 轴名称与单位"],\n'
        '  "panels": [{"panel": "a", "title": "子图标题", "finding": "定量核心结论"}],\n'
        '  "key_trends": ["核心趋势 1", "核心趋势 2"],\n'
        '  "quantitative_findings": ["精确数值结论 1（带单位/误差/对比幅度）"],\n'
        '  "suggested_caption": "可直接放入顶刊 LaTeX \\caption{} 的学术英文图注（包含子图 a/b/c 说明）",\n'
        '  "quality_warnings": ["排版/清晰度/坐标轴/误差棒改进建议（无问题可为空列表）"]\n'
        "}"
    )

    user_content: Any = text_prompt
    if encoded:
        data_uri, _ = encoded
        user_content = [
            {"type": "text", "text": text_prompt},
            {"type": "image_url", "image_url": {"url": data_uri}},
        ]

    try:
        resp = await complete_chat(
            cfg=chat_cfg,
            messages=[
                {
                    "role": "system",
                    "content": "You are a scientific visualization analyst. Extract exact trends, panels, and publication-grade LaTeX captions strictly as JSON. Never invent numbers.",
                },
                {"role": "user", "content": user_content},
            ],
            tools=None,
            stream=False,
            max_tokens=2000,
        )
    except PrivacyBlockedError:
        raise
    except Exception as exc:
        return _deterministic_fdv(f"外部视觉模型暂不可用（{exc}），已自动回退至本地元数据与关联 CSV 生成结构化图件描述（FDV）。")
    raw = re.sub(r"^```(?:json)?\s*|\s*```$", "", resp.text.strip(), flags=re.I)
    m = re.search(r"\{[\s\S]*\}", raw)
    try:
        parsed = json.loads(m.group(0) if m else raw)
    except Exception:
        parsed = {}
    if not isinstance(parsed, dict) or not parsed:
        return _deterministic_fdv("视觉模型返回非标准 JSON，已回退至本地结构化图件描述。")

    panels_clean = []
    for p in parsed.get("panels") or []:
        if isinstance(p, dict) and (p.get("panel") or p.get("title")):
            panels_clean.append(
                {
                    "panel": str(p.get("panel") or "").strip().lower()[:4] or "a",
                    "title": str(p.get("title") or "").strip(),
                    "finding": str(p.get("finding") or "").strip(),
                }
            )
    return {
        "mode": "vision_multimodal" if encoded else "text_structured",
        "model": model_label,
        "chart_type": str(parsed.get("chart_type") or fig.get("file_kind", "figure").upper()),
        "axes_and_units": [str(x) for x in (parsed.get("axes_and_units") or [])][:10],
        "panels": panels_clean,
        "key_trends": [str(x) for x in (parsed.get("key_trends") or [])][:8],
        "quantitative_findings": [str(x) for x in (parsed.get("quantitative_findings") or [])][:10],
        "suggested_caption": str(parsed.get("suggested_caption") or "").strip(),
        "quality_warnings": [str(x) for x in (parsed.get("quality_warnings") or [])][:8],
        "privacy_report": resp.privacy_report,
    }


def _upsert_latex_section(tex: str, section_title: str, body: str) -> str:
    """Replace an existing \\section{...} body or insert cleanly before Limitations/Conclusion."""
    pat = re.compile(
        rf"(\\section\{{{re.escape(section_title)}\}})([\s\S]*?)(?=\\section\{{|\\bibliographystyle\{{|\\end\{{document\}})",
        re.I,
    )
    if pat.search(tex):
        return pat.sub(lambda m: f"{m.group(1)}\n{body.strip()}\n\n", tex, count=1)
    anchor = re.search(r"\\section\{Limitations|\\section\{Conclusion|\\bibliographystyle\{|\\end\{document\}", tex)
    block = f"\n\\section{{{section_title}}}\n{body.strip()}\n\n"
    if anchor:
        return tex[: anchor.start()] + block + tex[anchor.start() :]
    return tex + block


async def draft_paper_section(
    paper: dict[str, Any],
    figures: list[dict[str, Any]],
    venue: dict[str, Any] | None,
    *,
    mode: str = "results_discussion",
    instructions: str = "",
    model_profile_id: str = "",
) -> dict[str, Any]:
    """Draft Results & Discussion (or full manuscript / cross-venue adapt) grounded in Fig 1..N + CSV + BibTeX."""
    from .paper_audit import parse_bibtex_entries

    cfg = load_config()
    pair = resolve_model_profile(cfg, model_profile_id) if model_profile_id and model_profile_id != "primary" else None
    chat_cfg = pair[0] if pair else cfg.chat
    model_label = pair[1] if pair else (chat_cfg.model or "template-engine")
    two_col = bool(paper.get("two_column"))
    v = venue or get_venue(paper.get("venue_id", "")) or BUILTIN_VENUES[0]
    bib_keys = [e["key"] for e in parse_bibtex_entries(str(paper.get("references_bib") or ""))]

    # Pre-render canonical LaTeX blocks for every uploaded figure
    rendered_fig_blocks = {f["label"]: build_figure_latex(f, two_column=two_col) for f in figures}

    def _deterministic_draft(fallback_note: str = "") -> dict[str, Any]:
        if mode == "results_discussion":
            paras: list[str] = []
            for f in figures:
                lbl = f["label"]
                sub_refs = ""
                if f.get("subfigures"):
                    letters = [str(sf.get("panel") or "").strip() for sf in f["subfigures"] if sf.get("panel")]
                    if letters:
                        sub_refs = f" (panels {', '.join(letters)})"
                findings = [str(x).strip() for x in (f.get("key_findings") or []) if str(x).strip()]
                if not findings and (f.get("vision_analysis") or {}).get("quantitative_findings"):
                    findings = [str(x) for x in f["vision_analysis"]["quantitative_findings"]]
                ds = f.get("data_summary") or {}
                if not findings and ds.get("columns"):
                    for c in ds["columns"][:3]:
                        if c.get("numeric"):
                            findings.append(
                                f"{c['name']} achieved a mean of {c['mean']} ± {c['std']} (range {c['min']}–{c['max']}, n={c['n']})."
                            )
                detail = " ".join(_tex_safe(x) for x in findings) if findings else _tex_safe(f.get("caption") or f.get("title") or "the main experimental outcomes.")
                fig_heading = f.get("title") or f"Analysis of Figure {f.get('order_index', 1)}"
                paras.append(
                    f"\\subsection{{{_tex_safe(fig_heading)}}}\n"
                    f"Figure~\\ref{{{lbl}}}{sub_refs} summarizes the experimental observations. {detail}\n\n"
                    f"{rendered_fig_blocks[lbl]}"
                )
            section_body = "\n\n".join(paras) if paras else "% Upload figures in Figure Manager to generate grounded Results & Discussion."
            updated_tex_local = _upsert_latex_section(
                paper.get("manuscript_tex") or build_latex_skeleton(v, paper["title"], authors=paper["authors"], abstract_notes=paper["abstract_notes"], figures=figures, two_column=two_col),
                "Results and Discussion",
                section_body,
            )
        else:
            updated_tex_local = build_latex_skeleton(
                v,
                paper["title"],
                authors=paper.get("authors", "Anonymous Submission"),
                abstract_notes=paper.get("abstract_notes", ""),
                figures=figures,
                two_column=two_col,
            )
        return {
            "manuscript_tex": updated_tex_local,
            "generated_snippet": updated_tex_local if mode != "results_discussion" else section_body,
            "mode": "deterministic_template",
            "model": "local-latex-assembler",
            "note": fallback_note,
            "privacy_report": {"mode": cfg.privacy.mode, "is_local": True, "total_masked": 0},
        }

    # Offline / deterministic publication assembly when no API key is configured
    if not chat_cfg.api_key.strip() and not is_local_url(chat_cfg.base_url):
        return _deterministic_draft("未配置写作模型密钥，已自动使用本地图件与 CSV 真相组装标准 LaTeX。")

    # Build grounded figure + CSV dossier for the writing LLM
    fig_dossier_lines: list[str] = []
    for f in figures:
        va = f.get("vision_analysis") or {}
        ds = f.get("data_summary") or {}
        csv_stats = "; ".join(
            f"{c['name']}: mean={c['mean']}±{c['std']}, min={c['min']}, max={c['max']} (n={c['n']})"
            for c in (ds.get("columns") or [])[:6]
            if c.get("numeric")
        )
        panels_s = "; ".join(f"({sf.get('panel')}) {sf.get('title')}: {sf.get('finding')}" for sf in (f.get("subfigures") or []))
        fig_dossier_lines.append(
            f"### Fig. {f['order_index']} | label=`{f['label']}` | span={'figure*' if (two_col and f.get('layout_span') == 'double') else 'figure'}\n"
            f"- 标题: {f.get('title')}\n"
            f"- 图注: {f.get('caption') or va.get('suggested_caption') or '待生成'}\n"
            f"- 子图面板: {panels_s or '单面板'}\n"
            f"- 定量结论: {'; '.join(f.get('key_findings') or va.get('quantitative_findings') or []) or '无'}\n"
            f"- 关联 CSV 统计真相: {csv_stats or '无'}\n"
            f"- 标准 LaTeX 代码块（请原样嵌入）:\n```latex\n{rendered_fig_blocks[f['label']]}\n```"
        )

    layout_desc = "双栏 (Two-Column，单栏图用 \\begin{figure}，跨栏大图用 \\begin{figure*})" if two_col else "单栏 (Single-Column，使用 \\begin{figure})"
    cite_rule = (
        f"只允许使用以下已登记的 BibTeX 键做 \\cite{{...}}：{', '.join(bib_keys)}；严禁凭空编造任何不存在的引文键！"
        if bib_keys
        else "当前 references.bib 为空，请勿编造虚假 \\cite{...} 键，如需引用请用 % TODO: cite ... 注释标明。"
    )

    if mode == "results_discussion":
        task_instruction = (
            "请基于下方已上传的全部真实科研图件（Fig. 1..N）及其关联 CSV 统计真相，"
            "撰写可直接发表于目标顶刊/顶会的 **Results and Discussion** 章节 LaTeX 正文。\n"
            "硬性要求：\n"
            "1. 必须原样嵌入每个图件的标准 `\\begin{figure}` / `\\begin{figure*}`、`\\includegraphics`、`\\caption`、`\\label{fig:...}` 代码块。\n"
            "2. 正文必须用 `Figure~\\ref{fig:...}` 逐一深度解读每张图件及子图面板（a/b/c），严格引用真实定量数值，严禁虚构未在图件/CSV中出现的任何数字。\n"
            "3. 仅输出 Results and Discussion 章节内部 LaTeX 内容（包含 \\subsection、正文段落与 figure 环境，不要输出 \\documentclass 或 \\begin{document}）。"
        )
    elif mode == "adapt":
        task_instruction = (
            f"请将现有手稿改排并润色以严格适配目标会场 **{v['short_name']}**（{layout_desc}，页数要求：{v.get('page_limit')}，规范：{v.get('notes')}）。\n"
            "保留全部已上传图件的 \\begin{figure}/\\begin{figure*}、\\label{fig:...} 与 \\ref{fig:...}，补齐目标会场要求章节（如 Limitations / Ethics / Broader Impact），输出完整的 \\documentclass...\\end{document} LaTeX 源码。"
        )
    else:
        task_instruction = (
            f"请围绕论文题目「{paper['title']}」与已上传的真实科研图件，撰写适配目标会场 **{v['short_name']}**（{layout_desc}）的完整可编译 LaTeX 论文初稿（包含 Abstract、Introduction、Related Work、Methodology、Results and Discussion、Limitations and Ethics、Conclusion）。\n"
            "务必原样嵌入所有图件的 \\begin{figure}/\\begin{figure*} 与 \\label{fig:...}，并在 Results and Discussion 中用 Figure~\\ref{fig:...} 展开严谨定量分析。直接输出完整 LaTeX 源码。"
        )

    from . import project_hub

    kb_paper_ctx = ""
    try:
        kb_paper_ctx = project_hub.build_knowledge_context(paper.get("project_id") or "default", target="paper", max_chars=1800)
    except Exception:
        kb_paper_ctx = ""

    prompt = (
        f"目标会场：{v['short_name']} — {v['name']}（{layout_desc}）\n"
        f"论文题目：{paper['title']}\n"
        f"作者：{paper.get('authors', 'Anonymous Submission')}\n"
        f"研究背景与核心要点：{paper.get('abstract_notes') or '（未补充）'}\n"
        f"附加写作指令：{instructions.strip() or '保持严谨学术英文表达，逻辑清晰、定量精准。'}\n"
        f"引文约束：{cite_rule}\n\n"
        + (f"{kb_paper_ctx}\n\n" if kb_paper_ctx else "")
        + f"【科研图件与原始数据资产库】\n{chr(10).join(fig_dossier_lines) or '（尚未上传图件）'}\n\n"
        + (f"【现有手稿片段参考】\n{str(paper.get('manuscript_tex') or '')[:6000]}\n\n" if mode == "adapt" else "")
        + task_instruction
    )

    try:
        resp = await complete_chat(
            cfg=chat_cfg,
            messages=[
                {
                    "role": "system",
                    "content": "You are a publication-grade scientific LaTeX writer. Output clean, compilable LaTeX strictly grounded in provided figures and CSV numbers. Never invent metrics or citations.",
                },
                {"role": "user", "content": prompt},
            ],
            tools=None,
            stream=False,
            max_tokens=4800,
        )
    except PrivacyBlockedError:
        raise
    except Exception as exc:
        return _deterministic_draft(f"外部写作模型暂不可用（{exc}），已自动回退至本地图件/CSV 组装引擎生成标准 LaTeX。")
    gen = re.sub(r"^```(?:latex|tex)?\s*|\s*```$", "", resp.text.strip(), flags=re.I)

    if mode == "results_discussion" and "\\begin{document}" not in gen:
        # Ensure every figure block is present even if LLM forgot one
        for lbl, block in rendered_fig_blocks.items():
            if f"\\label{{{lbl}}}" not in gen:
                gen += "\n\n" + block
        base_tex = paper.get("manuscript_tex") or build_latex_skeleton(
            v, paper["title"], authors=paper.get("authors", ""), abstract_notes=paper.get("abstract_notes", ""), figures=figures, two_column=two_col
        )
        updated_tex = _upsert_latex_section(base_tex, "Results and Discussion", gen)
    else:
        updated_tex = gen

    return {
        "manuscript_tex": updated_tex,
        "generated_snippet": gen,
        "mode": f"llm_{mode}",
        "model": model_label,
        "privacy_report": resp.privacy_report,
    }


def build_submission_zip(paper: dict[str, Any]) -> bytes:
    """Create an Overleaf/arXiv-ready submission ZIP with main.tex, references.bib, figures, data & audit report."""
    sync_paper_workspace_files(paper)
    cwd = Path(paper["cwd"])
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for fname in ("main.tex", "references.bib", "paper_manifest.json"):
            fp = cwd / fname
            if fp.is_file():
                zf.write(fp, arcname=fname)
        for sub in ("figures", "data"):
            sdir = cwd / sub
            if sdir.is_dir():
                for f in sdir.rglob("*"):
                    if f.is_file():
                        zf.write(f, arcname=f.relative_to(cwd).as_posix())
        review = paper.get("review_report") or {}
        if review:
            zf.writestr("review_report.json", json.dumps(review, ensure_ascii=False, indent=2))
        bib_rep = paper.get("bib_report") or {}
        if bib_rep:
            zf.writestr("bib_verification.json", json.dumps(bib_rep, ensure_ascii=False, indent=2))
        readme = (
            f"ProbeLab Paper Studio 2.0 Submission Bundle\n"
            f"Title: {paper.get('title')}\n"
            f"Venue: {paper.get('venue_id')}\n"
            f"Compile locally:\n"
            f"  pdflatex main.tex && bibtex main && pdflatex main.tex && pdflatex main.tex\n"
            f"Or upload this ZIP directly to Overleaf.\n"
        )
        zf.writestr("README_compile.txt", readme)
    return buf.getvalue()


def compile_paper_latex(paper: dict[str, Any]) -> dict[str, Any]:
    """Run local pdflatex/xelatex check if available on host, returning diagnostics."""
    sync_paper_workspace_files(paper)
    cwd = Path(paper["cwd"])
    compiler = shutil.which("pdflatex") or shutil.which("xelatex")
    if not compiler:
        return {
            "compiled": False,
            "compiler": "",
            "message": "本机未检测到 pdflatex 或 xelatex。你可以直接点击「下载投稿包 (ZIP)」一键上传至 Overleaf 编译，或安装 TeX Live / MiKTeX 后本机编译。",
            "errors": [],
            "warnings": [],
            "pdf_available": False,
        }
    try:
        proc = subprocess.run(
            [compiler, "-interaction=nonstopmode", "-halt-on-error", "main.tex"],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            encoding="utf-8",
            errors="replace",
            timeout=60,
        )
        log_text = (proc.stdout or "") + "\n" + (proc.stderr or "")
        errors = [ln.strip() for ln in log_text.splitlines() if ln.strip().startswith("! ")][:15]
        warnings = [ln.strip() for ln in log_text.splitlines() if "LaTeX Warning:" in ln or "Overfull \\hbox" in ln][:15]
        pdf_ok = (cwd / "main.pdf").is_file() and proc.returncode == 0
        return {
            "compiled": pdf_ok,
            "compiler": Path(compiler).name,
            "exit_code": proc.returncode,
            "message": "本机 LaTeX 编译通过，已生成 main.pdf！" if pdf_ok else "编译返回错误，请查看下方日志。",
            "errors": errors,
            "warnings": warnings,
            "pdf_available": pdf_ok,
        }
    except Exception as exc:
        return {
            "compiled": False,
            "compiler": Path(compiler).name,
            "message": f"编译执行异常：{exc}",
            "errors": [str(exc)],
            "warnings": [],
            "pdf_available": False,
        }
