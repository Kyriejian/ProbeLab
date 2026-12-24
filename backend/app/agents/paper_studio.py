"""Paper Preparation Studio: venue catalog, live deadline countdown, and LaTeX/Markdown scaffolding."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from .. import storage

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

BUILTIN_VENUES: list[dict[str, Any]] = [
    {
        "id": "acl-2027-arr",
        "short_name": "ACL 2027 (ARR)",
        "name": "Annual Meeting of the Association for Computational Linguistics",
        "discipline": "Computer Science",
        "deadline_iso": "2027-01-04T23:59:00Z",
        "deadline_label": "Jan 4, 2027 · 23:59 AoE (ARR)",
        "template_format": "acl-latex",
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
        "page_limit": "8 pages + impact & refs",
        "url": "https://icml.cc/",
        "notes": "Two-column ICML style; mandatory Impact Statement.",
    },
    {
        "id": "aime-2027",
        "short_name": "AIME 2027",
        "name": "International Conference on Artificial Intelligence in Medicine",
        "discipline": "Medicine & Life Sciences",
        "deadline_iso": "2027-02-15T23:59:00Z",
        "deadline_label": "Feb 15, 2027 · Springer LNCS",
        "template_format": "lncs-latex",
        "page_limit": "10 pages LNCS",
        "url": "https://aime27.aimedicine.info/",
        "notes": "Springer LNCS format; clinical validation & reproducibility highlighted.",
    },
    {
        "id": "nature-methods",
        "short_name": "Nature Methods",
        "name": "Nature Methods — Research Article",
        "discipline": "Medicine & Life Sciences",
        "deadline_iso": "",
        "deadline_label": "Rolling Submission",
        "template_format": "nature-latex",
        "page_limit": "~3,500 words + Methods",
        "url": "https://www.nature.com/nmeth/",
        "notes": "Structured Abstract (<=150 words), Main, Online Methods, Reporting Summary, Code Availability.",
    },
    {
        "id": "bicob-2027",
        "short_name": "BICOB 2027",
        "name": "International Conference on Bioinformatics and Computational Biology",
        "discipline": "Medicine & Life Sciences",
        "deadline_iso": "2027-01-25T23:59:00Z",
        "deadline_label": "Jan 25, 2027 · EasyChair",
        "template_format": "ieee-latex",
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
        "page_limit": "Article / Communication",
        "url": "https://pubs.acs.org/journal/jacsat",
        "notes": "ACS achemso template; TOC graphic (3.25 x 1.75 in) required.",
    },
    {
        "id": "cpe-powereng-2027",
        "short_name": "CPE-POWERENG 2027",
        "name": "IEEE International Conference on Compatibility, Power Electronics and Power Engineering",
        "discipline": "Energy & Environment",
        "deadline_iso": "2027-02-20T23:59:00Z",
        "deadline_label": "Feb 20, 2027 · IEEE",
        "template_format": "ieee-latex",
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


def list_venues(discipline: str = "All disciplines", query: str = "") -> list[dict[str, Any]]:
    combined = [dict(v) for v in BUILTIN_VENUES] + storage.list_custom_venues()
    q = query.strip().lower()
    results = []
    for v in combined:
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


def build_latex_skeleton(venue: dict[str, Any], title: str) -> str:
    from .literature import _escape_tex
    title = _escape_tex(title)
    venue = {key: " ".join(value.splitlines()) if isinstance(value, str) else value for key, value in venue.items()}
    fmt = venue.get("template_format", "acl-latex")
    doc_class = "\\documentclass[11pt,twocolumn]{article}" if "two" in venue.get("notes", "").lower() or "acl" in fmt or "ieee" in fmt else "\\documentclass[11pt]{article}"
    return f"""{doc_class}
\\usepackage[utf8]{{inputenc}}
\\usepackage{{amsmath,amssymb,graphicx,booktabs,hyperref}}
\\usepackage[margin=1in]{{geometry}}

% Target Venue: {venue.get('short_name')} — {venue.get('name')}
% Notes: {venue.get('notes', '')}

\\title{{{title}}}
\\author{{Anonymous Submission}}
\\date{{}}

\\begin{{document}}
\\maketitle

\\begin{{abstract}}
% Concise summary of problem, method, key quantitative results, and significance.
\\end{{abstract}}

\\section{{Introduction}}
% Motivation, gap in prior work, and main contributions.

\\section{{Related Work}}
% Structured comparison with verified citations.

\\section{{Methodology}}
% Formal problem setup, equations, and algorithmic details.

\\section{{Experiments}}
% Datasets, baselines, metrics, main results table, and ablations.

\\section{{Limitations and Ethics}}
% Honest scope boundaries and broader impact.

\\section{{Conclusion}}
% Summary and future directions.

\\bibliographystyle{{plain}}
\\bibliography{{references}}
\\end{{document}}
"""
