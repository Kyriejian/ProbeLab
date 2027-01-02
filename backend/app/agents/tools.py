"""Workspace-sandboxed coding, execution, live literature search, PPTX, and vectorization tools."""
from __future__ import annotations

import asyncio
import difflib
import importlib.util
import ipaddress
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import time
import uuid
from defusedxml import ElementTree as ET
from pathlib import Path
from typing import Any, Awaitable, Callable
from urllib.parse import quote_plus, urlparse

import httpx
from pypdf import PdfReader

from .. import crystals as crystals_mod
from .. import storage
from ..config import IS_FROZEN, load_config, resolve_external_python
from . import (
    claim_entailment,
    data_profiler,
    fulltext,
    infra,
    lit_library,
    literature,
    mcp_manager,
    pub_figure,
    self_healing_repro,
    stats_engine,
    table_analysis,
)
from ..files.workspace_fs import (
    detect_preview_kind,
    list_workspace_tree,
    resolve_safe_path,
)

MAX_TOOL_OUTPUT_CHARS = 16000

_DESTRUCTIVE_PATTERNS = (
    re.compile(r"\brm\s+-[a-z]*[rf]", re.I),
    re.compile(r"\bremove-item\b.*(-recurse|-force)", re.I),
    re.compile(r"\bdel\s+/[sfq]", re.I),
    re.compile(r"\brmdir\s+/s", re.I),
    re.compile(r"\b(format|diskpart|shutdown|restart-computer|stop-computer|mkfs|dd\s+if=)\b", re.I),
    re.compile(r"\breg\s+delete\b", re.I),
    re.compile(r"\bgit\s+(reset\s+--hard|clean\s+-[a-z]*f|push\s+.*--force)", re.I),
    re.compile(r"\bsudo\b", re.I),
)


def is_destructive_command(command: str) -> bool:
    """Return True if a shell command matches high-risk/destructive system or VCS patterns."""
    raw = (command or "").strip()
    return any(pat.search(raw) for pat in _DESTRUCTIVE_PATTERNS)


def _unified_diff(old_text: str, new_text: str, rel_path: str, max_lines: int = 80) -> str:
    diff_lines = list(
        difflib.unified_diff(
            old_text.splitlines(),
            new_text.splitlines(),
            fromfile=f"a/{rel_path}",
            tofile=f"b/{rel_path}",
            lineterm="",
            n=2,
        )
    )
    if not diff_lines:
        return ""
    if len(diff_lines) > max_lines:
        diff_lines = diff_lines[:max_lines] + [f"... (+{len(diff_lines) - max_lines} diff lines truncated)"]
    return "\n".join(diff_lines)


def _truncate(text: str, limit: int = MAX_TOOL_OUTPUT_CHARS) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n\n... [truncated {len(text) - limit} chars]"


def _is_public_url(url: str) -> bool:
    parsed = urlparse(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname:
        return False
    host = parsed.hostname.lower()
    if host in {"localhost", "127.0.0.1", "::1"} or host.endswith(".local"):
        return False
    try:
        infos = socket.getaddrinfo(host, None)
        for info in infos:
            addr = ipaddress.ip_address(info[4][0])
            if addr.is_private or addr.is_loopback or addr.is_link_local or addr.is_reserved or addr.is_multicast:
                return False
    except Exception:
        return False
    return True


def tool_definitions() -> list[dict[str, Any]]:
    """OpenAI function-calling schema for all built-in scientific research tools."""
    return [
        {"type": "function", "function": {
            "name": "search_literature",
            "description": "Search across scholarly indexes (OpenAlex, arXiv, PubMed, Crossref, EuropePMC, optional Semantic Scholar) with full abstracts, smart deduplication, and OA PDF links. Saves JSON, Markdown and BibTeX. Use concise keywords or a DOI, never private text.",
            "parameters": {"type": "object", "properties": {
                "query": {"type": "string"}, "from_year": {"type": "integer"},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50},
                "sources": {"type": "array", "items": {"type": "string", "enum": list(literature.SOURCES)}},
            }, "required": ["query"]},
        }},
        {"type": "function", "function": {
            "name": "expand_citations",
            "description": "Bidirectional citation snowballing via OpenAlex: expand a seed paper (DOI, OpenAlex ID, or title fragment) into backward references and/or forward citing works with reconstructed full abstracts.",
            "parameters": {"type": "object", "properties": {
                "identifier": {"type": "string", "description": "Seed paper DOI, OpenAlex ID (e.g. W2741809807), or title fragment."},
                "direction": {"type": "string", "enum": ["both", "backward", "forward"], "description": "Citation expansion direction (default both)."},
                "limit": {"type": "integer", "minimum": 1, "maximum": 50, "description": "Max items per direction (default 20)."},
            }, "required": ["identifier"]},
        }},
        {"type": "function", "function": {
            "name": "fetch_paper_fulltext",
            "description": "Safely download an open-access academic paper (PDF with magic-byte validation, or EuropePMC OA XML fallback) by DOI, arXiv ID, or direct PDF URL into the workspace for reading.",
            "parameters": {"type": "object", "properties": {
                "url_or_doi": {"type": "string", "description": "DOI, arXiv ID, or direct public HTTP/HTTPS PDF URL."},
                "subdir": {"type": "string", "description": "Workspace-relative target folder (default 'papers')."},
                "filename": {"type": "string", "description": "Optional output filename stem."},
            }, "required": ["url_or_doi"]},
        }},
        {"type": "function", "function": {
            "name": "profile_table", "description": "Compute CSV/TSV descriptive statistics, missingness plot and report locally.",
            "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
        }},
        {
            "type": "function",
            "function": {
                "name": "list_files",
                "description": "List files and directories inside the current research task workspace.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "Relative subdirectory path, or empty for workspace root."}
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "read_file",
                "description": "Read a text, code, CSV, JSON, Markdown, LaTeX, or PDF file inside the workspace (or an allowed skill reference file).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "Relative path inside workspace."},
                        "start_line": {"type": "integer", "description": "1-based start line (optional)."},
                        "end_line": {"type": "integer", "description": "1-based end line inclusive (optional)."},
                        "start_page": {"type":"integer","description":"First physical PDF page, counting from 1. Read in batches of up to 30 pages."},
                        "end_page": {"type":"integer","description":"Last physical PDF page, inclusive."},
                    },
                    "required": ["path"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "write_file",
                "description": "Create or overwrite a file in the current workspace (e.g., Python scripts, reports, LaTeX manuscripts, CSV data, SVG figures).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string", "description": "Relative output path inside workspace."},
                        "content": {"type": "string", "description": "Full UTF-8 text content."},
                    },
                    "required": ["path", "content"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "edit_file",
                "description": "Replace an exact text snippet inside an existing workspace file and return a unified diff.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "path": {"type": "string"},
                        "target": {"type": "string"},
                        "replacement": {"type": "string"},
                        "replace_all": {"type": "boolean", "description": "Replace every occurrence instead of only the first (default false)."},
                    },
                    "required": ["path", "target", "replacement"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "glob_files",
                "description": "Find files matching a glob pattern (e.g. '**/*.py', 'data/*.csv', '**/*.cif') inside the workspace, sorted by latest modified.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "pattern": {"type": "string", "description": "Glob pattern such as '**/*.py' or '*.csv'."},
                        "path": {"type": "string", "description": "Optional relative subdirectory to search inside."},
                    },
                    "required": ["pattern"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "grep_files",
                "description": "Search text/regex pattern across files inside the current workspace.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "pattern": {"type": "string"},
                        "glob": {"type": "string", "description": "Optional filename filter like *.py or *.md."},
                    },
                    "required": ["pattern"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "inspect_environment",
                "description": "Probe installed local CLI tools (python, git, pytest, pdflatex, pymol, orca, vasp, pw.x, gmx, lmp, nvidia-smi, etc.) and key Python scientific libraries available on this host.",
                "parameters": {"type": "object", "properties": {}},
            },
        },
        {
            "type": "function",
            "function": {
                "name": "update_plan",
                "description": "Create or update your structured multi-step execution checklist displayed live to the user (like Claude Code TodoWrite). Call this before complex tasks and as each step finishes.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "todos": {
                            "type": "array",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "id": {"type": "string"},
                                    "task": {"type": "string"},
                                    "status": {"type": "string", "enum": ["pending", "in_progress", "done", "blocked"]},
                                },
                                "required": ["task", "status"],
                            },
                        }
                    },
                    "required": ["todos"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "run_python",
                "description": "Run a Python script or code snippet in the workspace directory with live terminal output streaming to perform data analysis, statistics, simulations, ML experiments, or generate publication plots.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "code": {"type": "string", "description": "Python code to execute."},
                        "script_path": {"type": "string", "description": "Optional workspace-relative .py file to execute instead of inline code."},
                        "timeout_seconds": {"type": "integer", "description": "Timeout in seconds (default 90, max 300)."},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "run_shell",
                "description": "Run a local terminal/shell command inside the workspace directory with live streaming output (e.g., git, pytest, python, pdflatex, pymol, DFT/MD binaries, CLI tools).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "command": {"type": "string"},
                        "cwd_subdir": {"type": "string", "description": "Optional workspace-relative subdirectory to run inside."},
                        "timeout_seconds": {"type": "integer", "description": "Timeout in seconds (default 60, max 240)."},
                    },
                    "required": ["command"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_arxiv",
                "description": "Search live scientific preprints and papers on arXiv with full abstracts and PDF links.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Search query (English keywords recommended)."},
                        "max_results": {"type": "integer", "minimum": 1, "maximum": 50, "description": "1 to 50 (default 8)."},
                        "sort_by": {"type": "string", "enum": ["relevance", "submittedDate", "lastUpdatedDate"]},
                    },
                    "required": ["query"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_openalex",
                "description": "Search OpenAlex scholarly literature database with reconstructed full abstracts, citation counts, referenced works, venues, years, and open-access PDFs.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "from_year": {"type": "integer", "description": "Optional start publication year filter."},
                        "max_results": {"type": "integer", "minimum": 1, "maximum": 50, "description": "1 to 50 (default 10)."},
                    },
                    "required": ["query"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_pubmed",
                "description": "Search biomedical, chemical, and life sciences papers in PubMed (NCBI esearch + efetch XML) with full structured abstracts, DOIs, and EuropePMC OA PDF candidates.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "from_year": {"type": "integer", "description": "Optional start publication year filter."},
                        "max_results": {"type": "integer", "minimum": 1, "maximum": 50, "description": "1 to 50 (default 8)."},
                    },
                    "required": ["query"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_europepmc",
                "description": "Search Europe PMC for biomedical, life sciences, and chemistry articles with full abstracts, DOIs, PMCIDs, and open-access PDF links.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "from_year": {"type": "integer", "description": "Optional start publication year filter."},
                        "max_results": {"type": "integer", "minimum": 1, "maximum": 50, "description": "1 to 50 (default 10)."},
                    },
                    "required": ["query"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_semantic_scholar",
                "description": "Search Semantic Scholar Graph API for academic papers with abstracts, citation counts, DOIs, arXiv IDs, and open-access PDF URLs.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string"},
                        "from_year": {"type": "integer", "description": "Optional start publication year filter."},
                        "max_results": {"type": "integer", "minimum": 1, "maximum": 50, "description": "1 to 50 (default 10)."},
                    },
                    "required": ["query"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_project_library",
                "description": "Search the current project's literature library papers and indexed fulltext/abstract chunks with page numbers, DOIs, and verified source quotes.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Search query in English or Chinese."},
                        "limit": {"type": "integer", "minimum": 1, "maximum": 30, "description": "Max chunks to return (default 6)."},
                    },
                    "required": ["query"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "get_library_paper_pages",
                "description": "Read fulltext or abstract page chunks of a specific paper stored in the current project literature library.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "paper_id": {"type": "string", "description": "Library paper ID."},
                        "pages": {
                            "description": "Optional page numbers to read, e.g. [1, 2] or '1-3'. Omit to read available pages.",
                            "oneOf": [
                                {"type": "array", "items": {"type": "integer"}},
                                {"type": "string"},
                                {"type": "integer"},
                            ],
                        },
                    },
                    "required": ["paper_id"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "import_papers_to_library",
                "description": "Import verified or retrieved papers from chat directly into the current project literature library with automatic deduplication.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "papers": {
                            "type": "array",
                            "description": "List of paper metadata objects to import.",
                            "items": {
                                "type": "object",
                                "properties": {
                                    "title": {"type": "string"},
                                    "authors": {"type": "array", "items": {"type": "string"}},
                                    "year": {"type": "integer"},
                                    "journal": {"type": "string"},
                                    "venue": {"type": "string"},
                                    "doi": {"type": "string"},
                                    "arxiv_id": {"type": "string"},
                                    "pmid": {"type": "string"},
                                    "openalex_id": {"type": "string"},
                                    "abstract": {"type": "string"},
                                    "oa_pdf_url": {"type": "string"},
                                    "bibtex_key": {"type": "string"},
                                    "tags": {"type": "array", "items": {"type": "string"}},
                                },
                                "required": ["title"],
                            },
                        }
                    },
                    "required": ["papers"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "list_project_hypotheses",
                "description": "List structured falsifiable hypothesis cards and precedent-check conclusions stored in the current project.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "status": {"type": "string", "description": "Optional status filter (e.g. draft, selected, validated, falsified, inconclusive)."},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "record_hypothesis_evidence",
                "description": "Write experimental, analytical, or replication findings back onto a project hypothesis card, updating its verdict status ('validated', 'falsified', or 'inconclusive') and appending an empirical evidence record.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "hypothesis_id": {"type": "string", "description": "Target project hypothesis ID."},
                        "verdict": {
                            "type": "string",
                            "enum": ["validated", "falsified", "inconclusive"],
                            "description": "Empirical verdict for the hypothesis.",
                        },
                        "summary": {"type": "string", "description": "Concise evidence summary referencing observed results and controls."},
                        "metrics": {"type": "object", "description": "Optional quantitative metrics map (e.g. {'k_obs': 0.48, 'fe_leaching_drop_pct': 62.5})."},
                    },
                    "required": ["hypothesis_id", "verdict", "summary"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "resolve_doi",
                "description": "Resolve a DOI via CrossRef to retrieve verified bibliographic metadata and BibTeX.",
                "parameters": {
                    "type": "object",
                    "properties": {"doi": {"type": "string"}},
                    "required": ["doi"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "fetch_web_page",
                "description": "Fetch readable text content from a public academic or documentation URL.",
                "parameters": {
                    "type": "object",
                    "properties": {"url": {"type": "string"}},
                    "required": ["url"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "create_presentation",
                "description": "Build a structured academic/scientific PPTX slide deck from a JSON specification (supports 9 layouts: cover, section, content, flow, comparison, metrics, table, bar, figure) and save it in the workspace.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "output_path": {"type": "string", "description": "Workspace-relative path ending in .pptx, e.g. slides/research_talk.pptx"},
                        "spec": {"type": "object", "description": "Deck spec with deckTitle, subtitle, theme ('light'|'dark'|'academic'), and slides array."},
                    },
                    "required": ["output_path", "spec"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "vectorize_image",
                "description": "Convert a raster PNG/JPEG image in the workspace into an editable clean SVG vector file.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "input_path": {"type": "string", "description": "Workspace-relative PNG/JPG path."},
                        "output_path": {"type": "string", "description": "Workspace-relative .svg output path."},
                        "colors": {"type": "integer", "description": "Number of quantized vector colors (4-24, default 10)."},
                    },
                    "required": ["input_path", "output_path"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "run_statistical_test",
                "description": "Run pure-numpy scientific statistical hypothesis tests offline (Welch/Student t-test, paired/one-sample t-test, one-way ANOVA with Tukey HSD, Mann-Whitney U, Wilcoxon, Kruskal-Wallis, chi-square, Fisher exact, normality diagnostics, p-value adjustment, Pearson/Spearman correlation, OLS regression).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "test_type": {
                            "type": "string",
                            "description": "Statistical test identifier, e.g. 'ttest_independent', 'anova_one_way', 'mann_whitney_u', 'correlation', 'ols', 'chi2_independence', 'fisher_exact_2x2', 'normality', 'adjust_pvalues'.",
                        },
                        "data": {
                            "type": "object",
                            "description": "Input data dictionary (e.g. {'a': [...], 'b': [...]} or {'groups': [[...], [...]]} or {'x': [...], 'y': [...]}).",
                        },
                        "options": {
                            "type": "object",
                            "description": "Optional test options (e.g. {'equal_var': false}, {'method': 'bh_fdr'}).",
                        },
                    },
                    "required": ["test_type", "data"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "fit_scientific_model",
                "description": "Fit nonlinear scientific models offline with parameter standard errors, 95% CIs, R², RMSE, and AIC/BIC (pseudo_first_order, pseudo_second_order, first_order_decay, langmuir, freundlich, michaelis_menten, arrhenius, spectrum_deconvolution for XPS/XRD/Raman/FTIR, eis_nyquist).",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "model_type": {
                            "type": "string",
                            "description": "Model name, e.g. 'pseudo_first_order', 'first_order_decay', 'arrhenius', 'langmuir', 'spectrum_deconvolution', 'eis_nyquist'.",
                        },
                        "x": {"type": "array", "items": {"type": "number"}, "description": "Independent variable values."},
                        "y": {"type": "array", "items": {"type": "number"}, "description": "Dependent response values."},
                        "options": {
                            "type": "object",
                            "description": "Optional model options (e.g. {'temperature_unit': 'C'}, {'peak_shape': 'gaussian', 'n_peaks': 2}, {'wavelength_nm': 0.15406, 'spectrum_kind': 'xrd'}).",
                        },
                    },
                    "required": ["model_type", "x", "y"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "render_publication_figure",
                "description": "Render a journal-grade publication figure (Nature/ACS/Science/RSC presets, colourblind-safe palettes) and write both SVG and 300 DPI PNG files into the workspace, returning concise metadata and file paths.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "spec": {
                            "type": "object",
                            "description": "Figure specification with figure_type ('scatter_fit', 'group_comparison', 'kinetics_isotherm', 'spectrum_deconv', 'nyquist_eis', 'multi_panel'), preset, palette, x_label, y_label, and data.",
                        },
                        "filename": {
                            "type": "string",
                            "description": "Optional output stem or workspace-relative path (defaults to figures/<figure_type>_<id>).",
                        },
                    },
                    "required": ["spec"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "run_self_healing_analysis",
                "description": "Profile a workspace CSV/TSV dataset and run self-healing Python replication with automatic error repair and independent dual-algorithm cross-verification.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "file_path": {"type": "string", "description": "Workspace-relative path to the CSV/TSV data file."},
                        "task_spec": {
                            "type": "object",
                            "description": "Replication task specification (e.g. {'task_type': 'summary_stats', 'columns': [...]} or 'group_diff', 'correlation', 'linear_regression', 'classification_eval', 'regression_eval', 'pca_variance').",
                        },
                        "max_repairs": {
                            "type": "integer",
                            "minimum": 0,
                            "maximum": 8,
                            "description": "Maximum self-healing repair attempts (default 3).",
                        },
                    },
                    "required": ["file_path", "task_spec"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "audit_manuscript_citations",
                "description": "Audit every cited LaTeX claim in a Paper Studio manuscript against the project literature library's indexed fulltext chunks, reporting supported, partial, contradicted, and missing-fulltext citations with exact line numbers.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "paper_id": {"type": "string", "description": "Target Paper Studio paper_id."},
                        "use_llm": {
                            "type": "boolean",
                            "description": "Whether to request optional LLM NLI review (strictly blocked under local_only privacy mode; defaults to false).",
                        },
                    },
                    "required": ["paper_id"],
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "search_research_crystals",
                "description": "Recall verified, researcher-approved scientific crystals (formulas, protocols, insights, pitfalls, literature notes) scoped to the current project or global workspace.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "query": {"type": "string", "description": "Optional keyword query to rank matching crystals."},
                        "crystal_type": {
                            "type": "string",
                            "enum": ["insight", "formula", "protocol", "dataset_fact", "pitfall", "literature_note"],
                            "description": "Optional crystal type filter.",
                        },
                        "limit": {"type": "integer", "minimum": 1, "maximum": 20, "description": "Max crystals to return (default 8)."},
                    },
                },
            },
        },
        {
            "type": "function",
            "function": {
                "name": "save_research_crystal",
                "description": "Propose a new research crystal for the researcher to review. Always saved as status='candidate' until explicitly verified by the user.",
                "parameters": {
                    "type": "object",
                    "properties": {
                        "title": {"type": "string", "description": "Concise title of the research crystal."},
                        "content": {"type": "string", "description": "Core finding, formula, protocol, dataset fact, or pitfall."},
                        "crystal_type": {
                            "type": "string",
                            "enum": ["insight", "formula", "protocol", "dataset_fact", "pitfall", "literature_note"],
                        },
                        "scope": {"type": "string", "enum": ["project", "global"]},
                        "source_kind": {
                            "type": "string",
                            "enum": ["literature_quote", "statistical_result", "repro_verification", "figure_artifact", "research_note"],
                        },
                        "evidence_quote": {"type": "string", "description": "Verbatim quote or numeric evidence grounding this crystal."},
                        "source_uri": {"type": "string", "description": "Optional probelab:// URI linking to the source artifact."},
                        "source_label": {"type": "string", "description": "Human-readable source description."},
                        "citation_key": {"type": "string", "description": "ONLY set when genuinely backed by an existing BibTeX key; leave empty otherwise."},
                        "tags": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["title", "content"],
                },
            },
        },
    ] + mcp_manager.build_agent_mcp_tools()[0]


_CITATION_BEARING_TOOLS = {
    "search_project_library",
    "get_library_paper_pages",
    "search_literature",
    "search_openalex",
    "search_arxiv",
    "search_pubmed",
    "search_europepmc",
    "search_semantic_scholar",
    "expand_citations",
    "import_papers_to_library",
}


def _tool_citations(parsed: dict[str, Any]) -> list[dict[str, Any]]:
    raw_cites = parsed.get("citations")
    if isinstance(raw_cites, list) and raw_cites:
        return [c for c in raw_cites if isinstance(c, dict)]
    candidates = parsed.get("hits") or parsed.get("papers") or parsed.get("items") or []
    if not isinstance(candidates, list) or not candidates:
        return []
    out: list[dict[str, Any]] = []
    for item in candidates:
        if not isinstance(item, dict):
            continue
        title = str(item.get("title") or "").strip()
        if not title:
            continue
        authors = item.get("authors") or []
        first_au = str(authors[0]).strip() if authors else ""
        yr = item.get("year")
        page_num = item.get("page_number")
        label = str(item.get("citation_label") or "").strip()
        if not label:
            au_tag = first_au.split()[-1] if first_au else title[:16]
            if len(authors) > 1:
                au_tag += "等"
            pg_tag = f", p.{page_num}" if page_num else ""
            label = f"[{au_tag}, {yr or 'n.d.'}{pg_tag}]"
        out.append(
            {
                "index": len(out) + 1,
                "label": label,
                "paper_id": str(item.get("paper_id") or item.get("id") or ""),
                "title": title,
                "year": yr,
                "doi": str(item.get("doi") or ""),
                "page_number": page_num if isinstance(page_num, int) and page_num > 0 else None,
                "exact_quote": str(item.get("quote") or item.get("exact_quote") or item.get("abstract") or "")[:280],
            }
        )
    return out


_R5_SUMMARY_TOOLS = {
    "run_statistical_test",
    "fit_scientific_model",
    "render_publication_figure",
    "run_self_healing_analysis",
    "audit_manuscript_citations",
    "search_research_crystals",
    "save_research_crystal",
}


def _tool_summary(name: str, data: dict[str, Any], citations: list[dict[str, Any]]) -> str:
    if name == "run_statistical_test":
        snippet = str(data.get("report_snippet_zh") or data.get("report_snippet_en") or "").strip()
        if snippet:
            return snippet[:240]
        tname = data.get("test_type") or data.get("test") or "统计检验"
        pval = data.get("p_value", data.get("p"))
        if pval is None and isinstance(data.get("welch"), dict):
            pval = data["welch"].get("p")
        return f"统计检验 {tname}" + (f" (p={pval:.4g})" if isinstance(pval, (int, float)) else "")
    if name == "fit_scientific_model":
        snippet = str(data.get("report_snippet_zh") or data.get("report_snippet_en") or "").strip()
        if snippet:
            return snippet[:240]
        mname = data.get("model") or data.get("model_type") or "模型拟合"
        r2 = data.get("r2")
        return f"科学拟合 {mname}" + (f" (R²={r2:.4f})" if isinstance(r2, (int, float)) else "")
    if name == "render_publication_figure":
        preset = data.get("preset") or "publication"
        svg_p = data.get("svg_path") or ""
        png_p = data.get("png_path") or ""
        return f"已生成出版级图件 ({preset})：{svg_p} & {png_p}"[:240]
    if name == "run_self_healing_analysis":
        task = data.get("task_type") or "analysis"
        status = data.get("status") or ("passed" if data.get("passed") else "failed")
        repairs = int(data.get("repair_attempts") or 0)
        dual = data.get("dual_verify") if isinstance(data.get("dual_verify"), dict) else {}
        verdict = dual.get("verdict") or "not_run"
        return f"自愈复算 ({task})：{status}，修复 {repairs} 次，双算法核验 {verdict}"[:240]
    if name == "audit_manuscript_citations":
        s = data.get("summary") if isinstance(data.get("summary"), dict) else {}
        return (
            f"引文句级核查共 {int(s.get('total_claims') or 0)} 条："
            f"支持 {int(s.get('supported') or 0)} / 部分 {int(s.get('partial') or 0)} / "
            f"矛盾 {int(s.get('contradicted') or 0)} / 缺全文 {int(s.get('unverified_no_fulltext') or 0)}"
        )[:240]
    if name == "search_research_crystals":
        return f"召回 {int(data.get('count') or 0)} 条已核验科研结晶"
    if name == "save_research_crystal":
        cry = data.get("crystal") if isinstance(data.get("crystal"), dict) else {}
        return f"已提交候选结晶（待人工核验）：{str(cry.get('title') or '')[:80]}"
    if isinstance(data.get("summary"), str) and data["summary"].strip():
        return data["summary"].strip()[:240]
    if name == "get_library_paper_pages":
        return f"读取 {len(citations)} 页原文"
    if name == "import_papers_to_library":
        return f"已导入 {data.get('imported', 0)} 篇文献"
    if name == "list_project_hypotheses":
        return f"找到 {data.get('count', 0)} 条假说"
    if name == "record_hypothesis_evidence":
        return str((data.get("recorded_evidence") or {}).get("summary") or "")[:240]
    if name == "search_project_library":
        return f"找到 {data.get('count', 0)} 处匹配，{len(citations)} 条引文"
    return f"找到 {data.get('count', len(citations))} 篇文献"


class ToolExecutor:
    def __init__(
        self,
        workspace_root: str | Path,
        extra_read_roots: list[Path] | None = None,
        project_id: str = "",
        isolated: bool = False,
    ) -> None:
        self.workspace_root = Path(workspace_root).expanduser().resolve()
        self.workspace_root.mkdir(parents=True, exist_ok=True)
        self.extra_read_roots = [p.resolve() for p in (extra_read_roots or []) if p.is_dir()]
        self.project_id = str(project_id or "").strip()
        self.isolated = bool(isolated)
        self.created_artifacts: list[dict[str, Any]] = []
        self.searches: list[dict] = []
        self.document_only = False
        self.plan_todos: list[dict[str, str]] = []
        self.last_diff: str = ""
        self.last_citations: list[dict[str, Any]] = []
        self.last_summary = ""
        self.turn_citations: list[dict[str, Any]] = []

    def save_bundle(self, kind: str, files: dict[str, str]) -> str:
        folder = f"{kind}/{uuid.uuid4().hex[:12]}"
        resolve_safe_path(self.workspace_root, folder).mkdir(parents=True)
        for name, content in files.items():
            file = resolve_safe_path(self.workspace_root, f"{folder}/{name}")
            with file.open("x", encoding="utf8", newline="") as stream:
                stream.write(content)
            self._record_artifact(file)
        return folder

    async def find_papers(self, args: dict) -> dict:
        result = await literature.search(self, args)
        if not result["counts"]:
            raise ValueError("所有文献来源均未响应，未得到检索结论。" + str(result["errors"]))
        if result["papers"]:
            result["folder"] = self.save_bundle("literature", {
                "records.json": json.dumps(result, ensure_ascii=False, indent=2),
                "references.bib": literature.bibliography(result["papers"]),
                "survey.md": literature.report(result),
            })
        self.searches.append(result)
        return result

    async def profile_table(self, path: str) -> str:
        target = resolve_safe_path(self.workspace_root, path)
        summary, files = await asyncio.to_thread(table_analysis.analyze, target)
        folder = self.save_bundle("analysis", files)
        return summary + f"\n\n统计报告、CSV 与缺失率图已保存到 `{folder}/`。"

    def _record_artifact(self, path: Path) -> None:
        try:
            rel = path.resolve().relative_to(self.workspace_root).as_posix()
        except ValueError:
            return
        entry = {"path": rel, "name": path.name, "preview_kind": detect_preview_kind(path)}
        if not any(a["path"] == rel for a in self.created_artifacts):
            self.created_artifacts.append(entry)

    async def execute(
        self,
        name: str,
        arguments: dict[str, Any],
        on_output: Callable[[str], Awaitable[None]] | None = None,
    ) -> tuple[str, bool, list[dict[str, Any]]]:
        """Execute one tool call. Returns (output_text, is_error, newly_created_artifacts)."""
        before = len(self.created_artifacts)
        self.last_diff = ""
        self.last_citations = []
        self.last_summary = ""
        try:
            pre_h = await infra.run_lifecycle_hooks(
                "pre_tool",
                payload={"event": "pre_tool", "tool": name, "arguments": arguments},
                cwd=self.workspace_root,
                match_target=name,
            )
            if pre_h.get("blocked"):
                return str(pre_h.get("reason") or f"工具 `{name}` 被生命周期钩子拦截。"), True, []

            if name == "search_literature":
                result = await self.find_papers(arguments)
                # The UI uses number as a display ordinal. Never label it as an issue in model input.
                out = json.dumps({**result, "papers":[
                    {**{k:v for k,v in paper.items() if k != "number"}, "search_rank":idx}
                    for idx,paper in enumerate(result["papers"],1)]}, ensure_ascii=False)
            elif name == "expand_citations":
                out = await self._tool_expand_citations(arguments)
            elif name == "fetch_paper_fulltext":
                out = await self._tool_fetch_paper_fulltext(arguments)
            elif name == "profile_table":
                out = await self.profile_table(arguments["path"])
            elif name == "list_files":
                items = list_workspace_tree(self.workspace_root, str(arguments.get("path") or ""))
                lines = [f"{'[DIR] ' if x['is_dir'] else ''}{x['path']} ({x['size']} B)" for x in items[:200]]
                out = "\n".join(lines) if lines else "(workspace is empty)"
            elif name == "glob_files":
                out = self._tool_glob_files(arguments)
            elif name == "read_file":
                out = self._tool_read_file(arguments)
            elif name == "write_file":
                out = self._tool_write_file(arguments)
            elif name == "edit_file":
                out = self._tool_edit_file(arguments)
            elif name == "grep_files":
                out = self._tool_grep_files(arguments)
            elif name == "inspect_environment":
                out = self._tool_inspect_environment()
            elif name == "update_plan":
                out = self._tool_update_plan(arguments)
            elif name == "run_python":
                out = await self._tool_run_python(arguments, on_output=on_output)
            elif name == "run_shell":
                out = await self._tool_run_shell(arguments, on_output=on_output)
            elif name == "search_arxiv":
                out = await self._tool_search_arxiv(arguments)
            elif name == "search_openalex":
                out = await self._tool_search_openalex(arguments)
            elif name == "search_pubmed":
                out = await self._tool_search_pubmed(arguments)
            elif name == "search_europepmc":
                out = await self._tool_search_europepmc(arguments)
            elif name == "search_semantic_scholar":
                out = await self._tool_search_semantic_scholar(arguments)
            elif name == "search_project_library":
                out = self._tool_search_project_library(arguments)
            elif name == "get_library_paper_pages":
                out = self._tool_get_library_paper_pages(arguments)
            elif name == "import_papers_to_library":
                out = self._tool_import_papers_to_library(arguments)
            elif name == "list_project_hypotheses":
                out = self._tool_list_project_hypotheses(arguments)
            elif name == "record_hypothesis_evidence":
                out = self._tool_record_hypothesis_evidence(arguments)
            elif name == "resolve_doi":
                out = await self._tool_resolve_doi(arguments)
            elif name == "fetch_web_page":
                out = await self._tool_fetch_web_page(arguments)
            elif name == "create_presentation":
                out = self._tool_create_presentation(arguments)
            elif name == "vectorize_image":
                out = self._tool_vectorize_image(arguments)
            elif name == "run_statistical_test":
                out = self._tool_run_statistical_test(arguments)
            elif name == "fit_scientific_model":
                out = self._tool_fit_scientific_model(arguments)
            elif name == "render_publication_figure":
                out = self._tool_render_publication_figure(arguments)
            elif name == "run_self_healing_analysis":
                out = await self._tool_run_self_healing_analysis(arguments)
            elif name == "audit_manuscript_citations":
                out = await self._tool_audit_manuscript_citations(arguments)
            elif name == "search_research_crystals":
                out = self._tool_search_research_crystals(arguments)
            elif name == "save_research_crystal":
                out = self._tool_save_research_crystal(arguments)
            elif name.startswith("mcp__"):
                _, routes = mcp_manager.build_agent_mcp_tools()
                target = routes.get(name)
                if not target:
                    return f"Unknown MCP tool: {name}", True, []
                out = await mcp_manager.call_mcp_tool(target[0], target[1], arguments)
            else:
                return f"Unknown tool: {name}", True, []
            out = infra.redact_vault_secrets(out)
            failed = name in {"run_python", "run_shell"} and out.splitlines()[0] != "Exit code: 0"
            if name in {"fetch_paper_fulltext", "expand_citations", "run_self_healing_analysis"}:
                try:
                    failed = json.loads(out).get("ok") is False
                except ValueError:
                    failed = True
            try:
                await infra.run_lifecycle_hooks(
                    "post_tool",
                    payload={"event": "post_tool", "tool": name, "failed": failed},
                    cwd=self.workspace_root,
                    match_target=name,
                )
            except Exception:
                pass
            if not failed and name in _CITATION_BEARING_TOOLS | {"list_project_hypotheses", "record_hypothesis_evidence"} | _R5_SUMMARY_TOOLS:
                try:
                    data = json.loads(out)
                except ValueError:
                    data = None
                if isinstance(data, dict):
                    if name in _CITATION_BEARING_TOOLS:
                        self.last_citations = self._number_citations(_tool_citations(data))
                    self.last_summary = _tool_summary(name, data, self.last_citations)
                    if self.last_citations:
                        # Put the shared numbering before long page text in the model's context.
                        data.pop("citations", None)
                        if name in {"search_project_library", "get_library_paper_pages"}:
                            labels = {(c["paper_id"], c["page_number"]): c["label"] for c in self.last_citations}
                            for row in data.get("hits") or data.get("chunks") or []:
                                paper_id = row.get("paper_id") or data.get("paper", {}).get("id")
                                key = (paper_id, row.get("page_number") or None)
                                if key in labels:
                                    row["citation_label"] = labels[key]
                        out = json.dumps({"citations": self.last_citations, **data}, ensure_ascii=False)
            return _truncate(out), failed, self.created_artifacts[before:]
        except Exception as exc:
            return infra.redact_vault_secrets(f"Tool `{name}` failed: {exc}"), True, self.created_artifacts[before:]

    def _number_citations(self, citations: list[dict[str, Any]]) -> list[dict[str, Any]]:
        def key(cite: dict[str, Any]) -> tuple[Any, ...]:
            return (cite.get("paper_id") or cite.get("doi") or cite.get("title"), cite.get("page_number"))

        known = {key(c): c for c in self.turn_citations}
        labels = {c["label"] for c in self.turn_citations}
        numbered = []
        for cite in citations:
            identity = key(cite)
            if identity not in known:
                index = len(known) + 1
                label = cite.get("label")
                if not label or label in labels or re.fullmatch(r"\[\d+\]", label):
                    label = f"[{index}]"
                known[identity] = {**cite, "index": index, "label": label}
                labels.add(label)
                self.turn_citations.append(known[identity])
            numbered.append(known[identity])
        return numbered

    def _resolve_readable(self, raw_path: str) -> Path:
        try:
            return resolve_safe_path(self.workspace_root, raw_path)
        except ValueError:
            cand = Path(raw_path).expanduser().resolve()
            for allowed in self.extra_read_roots:
                try:
                    cand.relative_to(allowed)
                    if cand.is_file():
                        return cand
                except ValueError:
                    continue
            raise

    def _tool_read_file(self, args: dict[str, Any]) -> str:
        target = self._resolve_readable(str(args.get("path") or ""))
        if not target.is_file():
            raise FileNotFoundError(f"未找到文件：{args.get('path')}，请核对路径后重试。")
        if target.suffix.lower() == ".docx":
            from docx import Document
            doc = Document(target)
            paragraphs = [para.text for para in doc.paragraphs]
            for table in doc.tables:
                paragraphs.extend(" | ".join(cell.text for cell in row.cells) for row in table.rows)
            text = "\n".join(paragraphs)
        elif target.suffix.lower() == ".pdf":
            reader = PdfReader(str(target))
            chunks = []
            low=int(args.get("start_page") or 1)
            high=min(len(reader.pages),int(args.get("end_page") or low+29))
            if not 1<=low<=high or high-low>=30:
                raise ValueError("PDF 页码越界或超过单次 30 页限制。")
            for idx, page in enumerate(reader.pages[low-1:high], low):
                txt = (page.extract_text() or "").strip()
                chunks.append(f"--- Page {idx}/{len(reader.pages)} ---\n{txt}")
            if high<len(reader.pages) and any(c.split("\n",1)[-1].strip() for c in chunks):
                chunks.append(f"下一批请指定 start_page={high+1}，共 {len(reader.pages)} 页。")
            return "\n\n".join(chunks) or "(PDF contained no extractable text)"
        else:
            text = target.read_text(encoding="utf-8", errors="replace")
        lines = text.splitlines()
        start = max(1, int(args.get("start_line") or 1))
        end = min(len(lines), int(args.get("end_line") or len(lines)))
        numbered = [f"{i}: {lines[i - 1]}" for i in range(start, end + 1)]
        return f"File: {target.name} (lines {start}-{end} of {len(lines)})\n" + "\n".join(numbered)

    def _tool_write_file(self, args: dict[str, Any]) -> str:
        target = resolve_safe_path(self.workspace_root, str(args["path"]))
        target.parent.mkdir(parents=True, exist_ok=True)
        old = target.read_text(encoding="utf-8", errors="replace") if target.is_file() else ""
        content = str(args.get("content") or "")
        target.write_text(content, encoding="utf-8")
        self._record_artifact(target)
        rel = target.relative_to(self.workspace_root).as_posix()
        if old:
            self.last_diff = _unified_diff(old, content, rel)
        else:
            preview_lines = content.splitlines()[:40]
            self.last_diff = "\n".join([f"--- /dev/null", f"+++ b/{rel}", *[f"+{ln}" for ln in preview_lines]])
        return f"Wrote {len(content.encode('utf-8'))} bytes to `{rel}`."

    def _tool_edit_file(self, args: dict[str, Any]) -> str:
        target = resolve_safe_path(self.workspace_root, str(args["path"]))
        if not target.is_file():
            raise FileNotFoundError(f"未找到文件：{args['path']}，请核对路径后重试。")
        old = target.read_text(encoding="utf-8")
        needle = str(args["target"])
        if needle not in old:
            raise ValueError("文件中未找到要替换的目标片段，请核对其内容后重试。")
        replace_all = bool(args.get("replace_all", False))
        updated = old.replace(needle, str(args["replacement"])) if replace_all else old.replace(needle, str(args["replacement"]), 1)
        target.write_text(updated, encoding="utf-8")
        self._record_artifact(target)
        rel = target.relative_to(self.workspace_root).as_posix()
        self.last_diff = _unified_diff(old, updated, rel)
        return f"Updated `{rel}`." + (f"\n```diff\n{self.last_diff}\n```" if self.last_diff else "")

    def _tool_glob_files(self, args: dict[str, Any]) -> str:
        pattern = str(args.get("pattern") or "*").strip()
        sub = resolve_safe_path(self.workspace_root, str(args.get("path") or ""))
        if not sub.is_dir():
            return f"Directory not found: {args.get('path')}"
        skip = {".git", "__pycache__", "node_modules", ".venv", ".pytest_cache"}
        matches: list[tuple[float, str, int]] = []
        for p in sub.glob(pattern):
            if not p.is_file() or any(part in skip for part in p.parts):
                continue
            try:
                st = p.stat()
                rel = p.relative_to(self.workspace_root).as_posix()
                matches.append((st.st_mtime, rel, st.st_size))
            except OSError:
                continue
        matches.sort(key=lambda x: x[0], reverse=True)
        if not matches:
            return f"No files matched `{pattern}`."
        return "\n".join(f"{rel} ({size} B)" for _, rel, size in matches[:150])

    def _tool_inspect_environment(self) -> str:
        cli_names = [
            "python", "git", "node", "npm", "uv", "pytest", "pdflatex", "xelatex", "bibtex",
            "ffmpeg", "pymol", "orca", "vasp_std", "pw.x", "gmx", "lmp", "obabel", "nvidia-smi",
        ]
        found_tools = {name: shutil.which(name) for name in cli_names if shutil.which(name)}
        py_pkgs = [
            "numpy", "scipy", "pandas", "matplotlib", "sklearn", "torch",
            "rdkit", "Bio", "ase", "pymatgen", "nibabel", "pydicom", "trimesh", "sympy", "statsmodels",
        ]
        found_pkgs = [pkg for pkg in py_pkgs if importlib.util.find_spec(pkg) is not None]
        ext_py = resolve_external_python()
        payload: dict[str, Any] = {
            "workspace": str(self.workspace_root),
            "python_executable": ext_py or "",
            "python_version": sys.version.split()[0],
            "frozen_portable": IS_FROZEN,
            "external_python_available": bool(ext_py),
            "cli_tools": found_tools,
            "python_packages": found_pkgs,
        }
        if IS_FROZEN and not ext_py:
            payload["limitation_note"] = "当前为便携版独立环境，未检测到外部 Python 解释器；离线文献复算可用，自定义 Python 执行需安装外部 Python。"
        return json.dumps(payload, ensure_ascii=False, indent=2)

    def _tool_update_plan(self, args: dict[str, Any]) -> str:
        raw = args.get("todos") or []
        cleaned: list[dict[str, str]] = []
        for idx, item in enumerate(raw[:20], 1):
            if not isinstance(item, dict) or not str(item.get("task") or "").strip():
                continue
            status = str(item.get("status") or "pending")
            if status not in {"pending", "in_progress", "done", "blocked"}:
                status = "pending"
            cleaned.append(
                {
                    "id": str(item.get("id") or f"step_{idx}"),
                    "task": str(item["task"]).strip()[:200],
                    "status": status,
                }
            )
        self.plan_todos = cleaned
        done_n = sum(1 for t in cleaned if t["status"] == "done")
        return f"Plan updated ({done_n}/{len(cleaned)} completed)."

    def _tool_grep_files(self, args: dict[str, Any]) -> str:
        pattern = re.compile(str(args["pattern"]), re.I)
        glob_pat = str(args.get("glob") or "*")
        hits: list[str] = []
        for path in self.workspace_root.rglob(glob_pat):
            if not path.is_file() or path.stat().st_size > 1_000_000:
                continue
            if any(p in {".git", "__pycache__", "node_modules"} for p in path.parts):
                continue
            try:
                for idx, line in enumerate(path.read_text(encoding="utf-8", errors="ignore").splitlines(), 1):
                    if pattern.search(line):
                        rel = path.relative_to(self.workspace_root).as_posix()
                        hits.append(f"{rel}:{idx}: {line.strip()[:180]}")
                        if len(hits) >= 80:
                            return "\n".join(hits)
            except OSError:
                continue
        return "\n".join(hits) if hits else "未找到匹配内容。"

    def _snapshot_mtimes(self) -> dict[Path, float]:
        snap: dict[Path, float] = {}
        for p in self.workspace_root.rglob("*"):
            if p.is_file() and "__pycache__" not in p.parts:
                try:
                    snap[p] = p.stat().st_mtime
                except OSError:
                    pass
        return snap

    async def _tool_run_python(
        self,
        args: dict[str, Any],
        on_output: Callable[[str], Awaitable[None]] | None = None,
    ) -> str:
        ext_py = resolve_external_python()
        if not ext_py:
            raise ValueError(
                "当前为便携版独立运行环境，未检测到本机外部 Python 解释器（已禁止将主程序当作 Python 递归启动）。"
                "离线文献复算无需外部 Python；如需执行自定义脚本，请安装 Python 并加入 PATH 或设置 PROBELAB_PYTHON。"
            )
        timeout = max(5, min(300, int(args.get("timeout_seconds") or 90)))
        before = self._snapshot_mtimes()
        script_path = args.get("script_path")
        if script_path:
            script = resolve_safe_path(self.workspace_root, str(script_path))
            cmd = [ext_py, str(script)]
        else:
            code = str(args.get("code") or "")
            if not code.strip():
                raise ValueError("请提供 `code` 或 `script_path` 参数。")
            cmd = [ext_py, "-c", code]

        return await self._run_process(cmd, timeout, before, on_output=on_output)

    async def _tool_run_shell(
        self,
        args: dict[str, Any],
        on_output: Callable[[str], Awaitable[None]] | None = None,
    ) -> str:
        timeout = max(5, min(240, int(args.get("timeout_seconds") or 60)))
        command = str(args["command"])
        run_cwd = (
            resolve_safe_path(self.workspace_root, str(args["cwd_subdir"]))
            if args.get("cwd_subdir")
            else self.workspace_root
        )
        cmd = ["powershell", "-NoProfile", "-NonInteractive", "-Command", command] if os.name == "nt" else ["/bin/sh", "-lc", command]
        return await self._run_process(cmd, timeout, self._snapshot_mtimes(), run_cwd=run_cwd, on_output=on_output)

    async def _run_process(
        self,
        cmd: list[str],
        timeout: int,
        before: dict[Path, float],
        *,
        run_cwd: Path | None = None,
        on_output: Callable[[str], Awaitable[None]] | None = None,
    ) -> str:
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "MPLBACKEND": "Agg"}
        try:
            env.update(infra.get_decrypted_secrets(scope="tools"))
        except Exception:
            pass
        proc = await asyncio.create_subprocess_exec(
            *cmd, cwd=str(run_cwd or self.workspace_root), stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL, env=env, start_new_session=os.name != "nt",
            creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0,
        )
        stdout_chunks: list[bytes] = []
        stderr_chunks: list[bytes] = []

        async def _drain(stream: asyncio.StreamReader | None, bucket: list[bytes]) -> None:
            if stream is None:
                return
            while True:
                chunk = await stream.read(1024)
                if not chunk:
                    break
                bucket.append(chunk)
                if on_output:
                    await on_output(infra.redact_vault_secrets(chunk.decode("utf-8", errors="replace")))

        try:
            await asyncio.wait_for(
                asyncio.gather(_drain(proc.stdout, stdout_chunks), _drain(proc.stderr, stderr_chunks), proc.wait()),
                timeout=timeout,
            )
        except (asyncio.CancelledError, asyncio.TimeoutError):
            if proc.returncode is None:
                if os.name == "nt":
                    await asyncio.to_thread(subprocess.run, ["taskkill.exe", "/PID", str(proc.pid), "/T", "/F"],
                                            capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
                else:
                    import signal
                    try:
                        os.killpg(proc.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                if proc.returncode is None:
                    try:
                        proc.kill()
                    except ProcessLookupError:
                        pass
            try:
                await proc.wait()
            except Exception:
                pass
            raise
        stdout = b"".join(stdout_chunks)
        stderr = b"".join(stderr_chunks)
        changed = [p for p, mtime in self._snapshot_mtimes().items() if before.get(p) != mtime]
        for path in changed:
            self._record_artifact(path)
        parts = [f"Exit code: {proc.returncode}"]
        for label, data in [("STDOUT", stdout), ("STDERR", stderr)]:
            if data.strip():
                parts.append(f"{label}:\n{data.decode('utf8', 'replace').strip()}")
        if changed:
            parts.append("Created/updated files: " + ", ".join(p.relative_to(self.workspace_root).as_posix() for p in changed))
        return "\n\n".join(parts)

    async def _tool_expand_citations(self, args: dict[str, Any]) -> str:
        result = await literature.expand_citations(
            identifier=str(args.get("identifier") or ""),
            direction=str(args.get("direction") or "both"),
            limit=int(args.get("limit") or 20),
        )
        return json.dumps(result, ensure_ascii=False, indent=2)

    async def _tool_fetch_paper_fulltext(self, args: dict[str, Any]) -> str:
        subdir = str(args.get("subdir") or "papers").strip() or "papers"
        dest_dir = resolve_safe_path(self.workspace_root, subdir)
        res = await fulltext.download_academic_pdf(
            url_or_doi=str(args.get("url_or_doi") or ""),
            dest_dir=dest_dir,
            filename=str(args.get("filename") or ""),
        )
        if res.get("ok") and res.get("path"):
            saved_path = Path(res["path"]).resolve()
            self._record_artifact(saved_path)
            try:
                res["path"] = saved_path.relative_to(self.workspace_root).as_posix()
            except ValueError:
                pass
        return json.dumps(res, ensure_ascii=False, indent=2)

    async def _tool_search_arxiv(self, args: dict[str, Any]) -> str:
        q = str(args["query"]).strip()
        max_results = max(1, min(literature.MAX_LIMIT, int(args.get("max_results") or 8)))
        sort_by = str(args.get("sort_by") or "relevance")
        url = (
            f"https://export.arxiv.org/api/query?search_query=all:{quote_plus(q)}"
            f"&start=0&max_results={max_results}&sortBy={sort_by}&sortOrder=descending"
        )
        literature.check_outbound_allowed(url)
        async with httpx.AsyncClient(timeout=25.0, follow_redirects=True) as client:
            resp = await client.get(url, headers={"User-Agent": literature.USER_AGENT})
            resp.raise_for_status()
        root = ET.fromstring(resp.text)
        ns = {"atom": "http://www.w3.org/2005/Atom"}
        items = []
        for entry in root.findall("atom:entry", ns):
            title = " ".join((entry.findtext("atom:title", "", ns) or "").split())
            summary = " ".join((entry.findtext("atom:summary", "", ns) or "").split())
            published = (entry.findtext("atom:published", "", ns) or "")[:10]
            aid = (entry.findtext("atom:id", "", ns) or "").strip()
            arxiv_id = literature.extract_arxiv_id(aid)
            authors = [a.findtext("atom:name", "", ns) or "" for a in entry.findall("atom:author", ns)][:10]
            oa_pdf_url = f"https://arxiv.org/pdf/{arxiv_id}.pdf" if arxiv_id else (aid.replace("/abs/", "/pdf/") if "/abs/" in aid else aid)
            items.append(
                {
                    "title": title,
                    "authors": authors,
                    "published": published,
                    "url": aid,
                    "arxiv_id": arxiv_id,
                    "doi": entry.findtext("{http://arxiv.org/schemas/atom}doi"),
                    "pdf_url": oa_pdf_url,
                    "oa_pdf_url": oa_pdf_url,
                    "abstract": summary,
                    "abstract_available": bool(summary),
                }
            )
        return json.dumps({"source": "arXiv", "count": len(items), "papers": items}, ensure_ascii=False, indent=2)

    async def _tool_search_openalex(self, args: dict[str, Any]) -> str:
        q = str(args["query"]).strip()
        max_results = max(1, min(literature.MAX_LIMIT, int(args.get("max_results") or 10)))
        params: dict[str, Any] = {"search": q, "per-page": max_results}
        if args.get("from_year"):
            params["filter"] = f"from_publication_date:{int(args['from_year'])}-01-01"
        url = "https://api.openalex.org/works"
        literature.check_outbound_allowed(url)
        async with httpx.AsyncClient(timeout=25.0, follow_redirects=True) as client:
            resp = await client.get(
                url,
                params=params,
                headers={"User-Agent": literature.USER_AGENT},
            )
            resp.raise_for_status()
            data = resp.json()
        papers = [literature.extract_openalex_work(w) for w in (data.get("results") or [])]
        return json.dumps({"source": "OpenAlex", "count": len(papers), "papers": papers}, ensure_ascii=False, indent=2)

    async def _tool_search_pubmed(self, args: dict[str, Any]) -> str:
        q = str(args["query"]).strip()
        max_results = max(1, min(literature.MAX_LIMIT, int(args.get("max_results") or 8)))
        esearch_url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/esearch.fcgi"
        efetch_url = "https://eutils.ncbi.nlm.nih.gov/entrez/eutils/efetch.fcgi"
        literature.check_outbound_allowed(esearch_url)
        params: dict[str, Any] = {
            "db": "pubmed",
            "term": q,
            "retmode": "json",
            "retmax": max_results,
            "sort": "relevance",
        }
        if args.get("from_year"):
            params["mindate"] = str(int(args["from_year"]))
            params["datetype"] = "pdat"
        headers = {"User-Agent": literature.USER_AGENT}
        async with httpx.AsyncClient(timeout=25.0, follow_redirects=True, headers=headers) as client:
            sr = await client.get(esearch_url, params=params)
            sr.raise_for_status()
            ids = (sr.json().get("esearchresult") or {}).get("idlist") or []
            if not ids:
                return json.dumps({"source": "PubMed", "count": 0, "papers": []}, ensure_ascii=False)
            ef = await client.get(
                efetch_url,
                params={"db": "pubmed", "id": ",".join(ids), "retmode": "xml"},
            )
            ef.raise_for_status()
            papers = literature.parse_pubmed_efetch_xml(ef.text)
        return json.dumps({"source": "PubMed", "count": len(papers), "papers": papers}, ensure_ascii=False, indent=2)

    async def _tool_search_europepmc(self, args: dict[str, Any]) -> str:
        q = str(args["query"]).strip()
        max_results = max(1, min(literature.MAX_LIMIT, int(args.get("max_results") or 10)))
        if args.get("from_year"):
            q = f"({q}) AND FIRST_PDATE:[{int(args['from_year'])}-01-01 TO 2099-12-31]"
        url = "https://www.ebi.ac.uk/europepmc/webservices/rest/search"
        literature.check_outbound_allowed(url)
        async with httpx.AsyncClient(timeout=25.0, follow_redirects=True) as client:
            resp = await client.get(
                url,
                params={"query": q, "format": "json", "resultType": "core", "pageSize": max_results},
                headers={"User-Agent": literature.USER_AGENT},
            )
            resp.raise_for_status()
            rows = (resp.json().get("resultList") or {}).get("result") or []
        papers = [literature.parse_europepmc_result(item) for item in rows]
        return json.dumps({"source": "EuropePMC", "count": len(papers), "papers": papers}, ensure_ascii=False, indent=2)

    async def _tool_search_semantic_scholar(self, args: dict[str, Any]) -> str:
        q = str(args["query"]).strip()
        max_results = max(1, min(literature.MAX_LIMIT, int(args.get("max_results") or 10)))
        url = "https://api.semanticscholar.org/graph/v1/paper/search"
        literature.check_outbound_allowed(url)
        params: dict[str, Any] = {
            "query": q,
            "limit": max_results,
            "fields": "paperId,title,abstract,year,authors,venue,citationCount,externalIds,openAccessPdf,url,publicationVenue",
        }
        if args.get("from_year"):
            params["year"] = f"{int(args['from_year'])}-"
        headers = {"User-Agent": literature.USER_AGENT}
        api_key = (os.environ.get("S2_API_KEY") or "").strip()
        if api_key:
            headers["x-api-key"] = api_key
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(url, params=params, headers=headers)
            resp.raise_for_status()
            rows = resp.json().get("data") or []
        papers = [literature.parse_semantic_scholar_paper(item) for item in rows if isinstance(item, dict)]
        return json.dumps({"source": "Semantic Scholar", "count": len(papers), "papers": papers}, ensure_ascii=False, indent=2)

    async def _tool_resolve_doi(self, args: dict[str, Any]) -> str:
        doi = re.sub(r"^https?://(dx\.)?doi\.org/", "", str(args["doi"]).strip(), flags=re.I)
        url = f"https://api.crossref.org/works/{quote_plus(doi)}"
        literature.check_outbound_allowed(url)
        async with httpx.AsyncClient(timeout=20.0, follow_redirects=True) as client:
            resp = await client.get(
                url,
                headers={"User-Agent": literature.USER_AGENT},
            )
            resp.raise_for_status()
            msg = resp.json().get("message") or {}
        authors = [f"{a.get('given', '')} {a.get('family', '')}".strip() for a in (msg.get("author") or [])[:10]]
        year = ((msg.get("published") or {}).get("date-parts") or [[None]])[0][0]
        title = (msg.get("title") or [""])[0]
        venue = (msg.get("container-title") or [""])[0]
        return json.dumps(
            {
                "doi": msg.get("DOI") or "",
                "title": title,
                "authors": authors,
                "year": year,
                "venue": venue,
                **literature.crossref_fields(msg),
                "is_referenced_by_count": msg.get("is-referenced-by-count"),
                "url": msg.get("URL"),
            },
            ensure_ascii=False,
            indent=2,
        )

    async def _tool_fetch_web_page(self, args: dict[str, Any]) -> str:
        url = str(args["url"]).strip()
        async with httpx.AsyncClient(timeout=25.0, follow_redirects=False) as client:
            for _ in range(5):
                if not await asyncio.to_thread(_is_public_url, url):
                    raise ValueError("仅支持访问公开的 HTTP/HTTPS 地址。")
                async with client.stream("GET", url, headers={"User-Agent": literature.USER_AGENT}) as resp:
                    if resp.has_redirect_location:
                        url = str(resp.url.join(resp.headers["location"]))
                        continue
                    resp.raise_for_status()
                    content = bytearray()
                    async for chunk in resp.aiter_bytes(chunk_size=32768):
                        content.extend(chunk)
                        if len(content) >= 512000:
                            break
                    html = content.decode(resp.encoding or "utf-8", errors="replace")[:250000]
                    break
            else:
                raise ValueError("网页重定向次数过多，请改用最终地址重试。")
        html = re.sub(r"<(script|style|noscript)[\s\S]*?</\1>", " ", html, flags=re.I)
        text = re.sub(r"<[^>]+>", " ", html)
        text = re.sub(r"\s+", " ", text).strip()
        return f"URL: {url}\n\n{text[:10000]}"

    def _tool_create_presentation(self, args: dict[str, Any]) -> str:
        from ..presentation.generator import build_presentation

        out_path = resolve_safe_path(self.workspace_root, str(args["output_path"]))
        if out_path.suffix.lower() != ".pptx":
            out_path = out_path.with_suffix(".pptx")
        info = build_presentation(args["spec"], out_path, self.workspace_root)
        self._record_artifact(out_path)
        return json.dumps(info, ensure_ascii=False, indent=2)

    def _tool_vectorize_image(self, args: dict[str, Any]) -> str:
        from ..media.vectorizer import vectorize_raster_file

        inp = resolve_safe_path(self.workspace_root, str(args["input_path"]))
        out = resolve_safe_path(self.workspace_root, str(args["output_path"]))
        colors = max(2, min(24, int(args.get("colors") or 10)))
        res = vectorize_raster_file(inp, out, max_colors=colors)
        self._record_artifact(out)
        return json.dumps(res, ensure_ascii=False, indent=2)

    def _effective_project_id(self) -> str:
        return self.project_id or "default"

    def _tool_search_project_library(self, args: dict[str, Any]) -> str:
        pid = self._effective_project_id()
        query = str(args.get("query") or "").strip()
        if not query:
            raise ValueError("请输入文献库检索关键词。")
        limit = max(1, min(30, int(args.get("limit") or 6)))
        chunks = storage.search_paper_chunks(pid, query, limit=limit)
        paper_cache: dict[str, dict[str, Any] | None] = {}
        hits: list[dict[str, Any]] = []
        citations: list[dict[str, Any]] = []
        seen_cites: set[tuple[str, int | None]] = set()
        for chunk in chunks:
            paper_id = str(chunk.get("paper_id") or "")
            if paper_id and paper_id not in paper_cache:
                paper_cache[paper_id] = storage.get_project_paper(pid, paper_id)
            paper = paper_cache.get(paper_id) or {}
            raw_page = int(chunk.get("page_number") or 0)
            scope = str(chunk.get("source_scope") or "fulltext")
            page_num: int | None = raw_page if (raw_page > 0 and scope != "abstract") else None
            label = lit_library.format_human_citation(paper, page_num, scope)
            quote = " ".join(str(chunk.get("text") or "").split())[:420]
            hits.append(
                {
                    "paper_id": paper_id,
                    "title": str(paper.get("title") or "未命名文献"),
                    "authors": paper.get("authors") or [],
                    "year": paper.get("year"),
                    "journal": str(paper.get("journal") or ""),
                    "doi": str(paper.get("doi") or ""),
                    "page_number": page_num,
                    "section": str(chunk.get("section") or ""),
                    "source_scope": scope,
                    "citation_label": label,
                    "quote": quote,
                    "score": float(chunk.get("score") or 0.0),
                }
            )
            cite_key = (paper_id, page_num)
            if cite_key not in seen_cites:
                seen_cites.add(cite_key)
                citations.append(
                    {
                        "index": len(citations) + 1,
                        "label": label,
                        "paper_id": paper_id,
                        "title": str(paper.get("title") or "未命名文献"),
                        "year": paper.get("year"),
                        "doi": str(paper.get("doi") or ""),
                        "page_number": page_num,
                        "exact_quote": quote[:280],
                    }
                )
        matched_papers = storage.list_project_papers(pid, query=query, limit=limit)
        paper_summaries = [
            {
                "id": p["id"],
                "title": p["title"],
                "authors": p.get("authors") or [],
                "year": p.get("year"),
                "journal": p.get("journal") or "",
                "doi": p.get("doi") or "",
                "fulltext_status": p.get("fulltext_status") or "none",
                "fulltext_pages": int(p.get("fulltext_pages") or 0),
                "abstract": str(p.get("abstract") or "")[:360],
            }
            for p in matched_papers
        ]
        return json.dumps(
            {
                "ok": True,
                "project_id": pid,
                "query": query,
                "count": len(hits),
                "hits": hits,
                "papers": paper_summaries,
                "citations": citations,
            },
            ensure_ascii=False,
            indent=2,
        )

    def _tool_get_library_paper_pages(self, args: dict[str, Any]) -> str:
        pid = self._effective_project_id()
        paper_id = str(args.get("paper_id") or "").strip()
        if not paper_id:
            raise ValueError("必须提供 paper_id。")
        paper = storage.get_project_paper(pid, paper_id)
        if not paper:
            raise ValueError(f"项目文献库中找不到论文：{paper_id}")
        all_chunks = storage.list_paper_chunks(pid, paper_id)
        raw_pages = args.get("pages")
        wanted_pages: set[int] = set()
        if isinstance(raw_pages, int):
            wanted_pages.add(raw_pages)
        elif isinstance(raw_pages, list):
            for p in raw_pages:
                try:
                    wanted_pages.add(int(p))
                except (TypeError, ValueError):
                    pass
        elif isinstance(raw_pages, str) and raw_pages.strip():
            for token in re.split(r"[,;\s]+", raw_pages.strip()):
                if "-" in token:
                    bounds = token.split("-", 1)
                    if bounds[0].isdigit() and bounds[1].isdigit():
                        lo, hi = int(bounds[0]), int(bounds[1])
                        for num in range(min(lo, hi), min(max(lo, hi), min(lo, hi) + 50) + 1):
                            wanted_pages.add(num)
                elif token.isdigit():
                    wanted_pages.add(int(token))
        selected = [c for c in all_chunks if int(c.get("page_number") or 0) in wanted_pages] if wanted_pages else list(all_chunks)
        rendered_chunks: list[dict[str, Any]] = []
        citations: list[dict[str, Any]] = []
        seen_pages: set[int | None] = set()
        budget = 14000
        used = 0
        for chunk in selected:
            text = str(chunk.get("text") or "")
            raw_page = int(chunk.get("page_number") or 0)
            scope = str(chunk.get("source_scope") or "fulltext")
            page_num: int | None = raw_page if (raw_page > 0 and scope != "abstract") else None
            label = lit_library.format_human_citation(paper, page_num, scope)
            if page_num not in seen_pages:
                seen_pages.add(page_num)
                citations.append(
                    {
                        "index": len(citations) + 1,
                        "label": label,
                        "paper_id": paper["id"],
                        "title": paper["title"],
                        "year": paper.get("year"),
                        "doi": paper.get("doi") or "",
                        "page_number": page_num,
                        "exact_quote": " ".join(text.split())[:240],
                    }
                )
            if len(rendered_chunks) >= 40 or (used + len(text) > budget and rendered_chunks):
                continue
            rendered_chunks.append(
                {
                    "page_number": raw_page,
                    "chunk_index": int(chunk.get("chunk_index") or 0),
                    "section": str(chunk.get("section") or ""),
                    "source_scope": scope,
                    "citation_label": label,
                    "text": text,
                }
            )
            used += len(text)
        return json.dumps(
            {
                "ok": True,
                "project_id": pid,
                "paper": {
                    "id": paper["id"],
                    "title": paper["title"],
                    "authors": paper.get("authors") or [],
                    "year": paper.get("year"),
                    "journal": paper.get("journal") or "",
                    "doi": paper.get("doi") or "",
                    "fulltext_status": paper.get("fulltext_status") or "none",
                    "fulltext_pages": int(paper.get("fulltext_pages") or 0),
                },
                "chunks": rendered_chunks,
                "total_chunks": len(all_chunks),
                "citations": citations,
            },
            ensure_ascii=False,
            indent=2,
        )

    def _tool_import_papers_to_library(self, args: dict[str, Any]) -> str:
        pid = self._effective_project_id()
        raw_papers = args.get("papers")
        if not isinstance(raw_papers, list) or not raw_papers:
            raise ValueError("papers 必须是非空的文献对象列表。")
        existing_ids = {p["id"] for p in storage.list_project_papers(pid, limit=500)}
        saved_papers: list[dict[str, Any]] = []
        added = 0
        updated = 0
        for item in raw_papers[:50]:
            if not isinstance(item, dict) or not str(item.get("title") or "").strip():
                continue
            payload = {
                **item,
                "source_type": item.get("source_type") or "search",
                "journal": item.get("journal") or item.get("venue") or "",
                "fulltext_status": item.get("fulltext_status") or ("abstract_only" if str(item.get("abstract") or "").strip() else "none"),
            }
            saved = storage.upsert_project_paper(pid, payload)
            if str(saved.get("abstract") or "").strip() and not storage.list_paper_chunks(pid, saved["id"]):
                storage.replace_paper_chunks(
                    pid,
                    saved["id"],
                    [
                        {
                            "page_number": 0,
                            "chunk_index": 0,
                            "section": "Abstract",
                            "source_scope": "abstract",
                            "text": str(saved["abstract"]),
                        }
                    ],
                )
                saved = storage.get_project_paper(pid, saved["id"]) or saved
            if saved["id"] in existing_ids:
                updated += 1
            else:
                added += 1
                existing_ids.add(saved["id"])
            saved_papers.append(
                {
                    "id": saved["id"],
                    "title": saved["title"],
                    "authors": saved.get("authors") or [],
                    "year": saved.get("year"),
                    "doi": saved.get("doi") or "",
                    "fulltext_status": saved.get("fulltext_status") or "none",
                }
            )
        return json.dumps(
            {
                "ok": True,
                "project_id": pid,
                "added": added,
                "updated": updated,
                "imported": len(saved_papers),
                "library_count": len(storage.list_project_papers(pid, limit=500)),
                "papers": saved_papers,
            },
            ensure_ascii=False,
            indent=2,
        )

    def _tool_list_project_hypotheses(self, args: dict[str, Any]) -> str:
        pid = self._effective_project_id()
        status = str(args.get("status") or "").strip()
        items = storage.list_research_hypotheses(pid, status=status or None, limit=50)
        compact = []
        for h in items:
            pc = h.get("precedent_check") if isinstance(h.get("precedent_check"), dict) else None
            compact.append(
                {
                    "id": h["id"],
                    "title": h["title"],
                    "status": h["status"],
                    "novelty_verdict": h.get("novelty_verdict") or "unchecked",
                    "hypothesis_statement": h.get("hypothesis_statement") or "",
                    "gap_summary": h.get("gap_summary") or "",
                    "mechanism_rationale": h.get("mechanism_rationale") or "",
                    "falsification_test": h.get("falsification_test") or {},
                    "precedent_summary": (pc or {}).get("summary") or "",
                    "precedent_verdict_label": (pc or {}).get("verdict_label") or "",
                    "review_history_count": len(h.get("review_history") or []),
                }
            )
        return json.dumps(
            {
                "ok": True,
                "project_id": pid,
                "count": len(compact),
                "hypotheses": compact,
            },
            ensure_ascii=False,
            indent=2,
        )

    def _tool_record_hypothesis_evidence(self, args: dict[str, Any]) -> str:
        pid = self._effective_project_id()
        hypothesis_id = str(args.get("hypothesis_id") or "").strip()
        verdict = str(args.get("verdict") or "").strip().lower()
        summary = str(args.get("summary") or "").strip()
        raw_metrics = args.get("metrics")
        if not hypothesis_id:
            raise ValueError("必须提供 hypothesis_id。")
        if verdict not in {"validated", "falsified", "inconclusive"}:
            raise ValueError("verdict 必须是 validated、falsified 或 inconclusive。")
        if not summary:
            raise ValueError("summary 不能为空，请写明实验/分析观测结果。")
        existing = storage.get_research_hypothesis(pid, hypothesis_id)
        if not existing:
            raise ValueError(f"当前项目找不到假说卡：{hypothesis_id}")
        metrics = dict(raw_metrics) if isinstance(raw_metrics, dict) else {}
        record = {
            "kind": "empirical_evidence",
            "verdict": verdict,
            "summary": summary[:2000],
            "metrics": metrics,
            "recorded_at": time.time(),
        }
        history = list(existing.get("review_history") or [])
        history.append(record)
        ftest = dict(existing.get("falsification_test") or {})
        ev_records = list(ftest.get("evidence_records") or [])
        ev_records.append(record)
        ftest["evidence_records"] = ev_records
        ftest["latest_verdict"] = verdict
        updated = storage.update_research_hypothesis(
            pid,
            hypothesis_id,
            status=verdict,
            review_history=history,
            falsification_test=ftest,
        )
        return json.dumps(
            {
                "ok": True,
                "project_id": pid,
                "hypothesis": updated,
                "recorded_evidence": record,
            },
            ensure_ascii=False,
            indent=2,
        )

    def _tool_run_statistical_test(self, args: dict[str, Any]) -> str:
        test_type = str(args.get("test_type") or "").strip()
        if not test_type:
            raise ValueError("必须提供 test_type。")
        data = args.get("data")
        if data is None:
            raise ValueError("必须提供 data。")
        options = args.get("options") if isinstance(args.get("options"), dict) else {}
        result = stats_engine.run_statistical_test(test_type, data, options)
        if isinstance(result, dict):
            compact = {k: v for k, v in result.items() if k != "reproduce_python"}
            result = {"ok": True, "test_type": test_type, **compact}
        return json.dumps(result, ensure_ascii=False, indent=2)

    def _tool_fit_scientific_model(self, args: dict[str, Any]) -> str:
        model_type = str(args.get("model_type") or "").strip()
        if not model_type:
            raise ValueError("必须提供 model_type。")
        x = args.get("x")
        y = args.get("y")
        if not isinstance(x, list) or not isinstance(y, list):
            raise ValueError("x 和 y 必须是数值数组。")
        options = args.get("options") if isinstance(args.get("options"), dict) else {}
        result = stats_engine.fit_scientific_model(model_type, x, y, options)
        if isinstance(result, dict):
            # Omit verbose script & dense curve arrays so LLM tool responses stay valid, compact JSON.
            compact = {
                k: v
                for k, v in result.items()
                if k not in {
                    "reproduce_python",
                    "x_fit",
                    "y_fit",
                    "ci_lo",
                    "ci_hi",
                    "components",
                    "baseline",
                    "background_subtracted",
                    "envelope",
                }
            }
            if isinstance(result.get("x_fit"), list):
                compact["fit_points_count"] = len(result["x_fit"])
            result = {"ok": True, "model_type": result.get("model") or model_type, **compact}
        return json.dumps(result, ensure_ascii=False, indent=2)

    def _tool_render_publication_figure(self, args: dict[str, Any]) -> str:
        spec = args.get("spec")
        if not isinstance(spec, dict):
            raise ValueError("spec 必须是图表规格对象。")
        rendered = pub_figure.render_publication_figure(spec)
        if not rendered.get("ok"):
            raise ValueError(str(rendered.get("error") or "出版级图件渲染失败。"))
        dpi = int(spec.get("dpi") or rendered.get("dpi") or 300)
        png_bytes = pub_figure.render_png_preview_bytes(spec, dpi=dpi)
        svg_text = str(rendered.get("svg_text") or rendered.get("svg") or "")

        raw_name = str(args.get("filename") or "").strip()
        if raw_name:
            cleaned = raw_name.replace("\\", "/").strip("/")
            if cleaned.lower().endswith((".svg", ".png")):
                cleaned = cleaned[:-4]
            if "/" in cleaned:
                rel_base = cleaned
            else:
                safe_stem = re.sub(r"[^A-Za-z0-9_\-.]+", "_", cleaned).strip("._-") or "pub_figure"
                rel_base = f"figures/{safe_stem}"
        else:
            ft_slug = re.sub(r"[^A-Za-z0-9_\-]+", "_", str(spec.get("figure_type") or "figure")).strip("_-") or "figure"
            rel_base = f"figures/{ft_slug}_{uuid.uuid4().hex[:8]}"

        svg_path = resolve_safe_path(self.workspace_root, f"{rel_base}.svg")
        png_path = resolve_safe_path(self.workspace_root, f"{rel_base}.png")
        svg_path.parent.mkdir(parents=True, exist_ok=True)
        svg_path.write_text(svg_text, encoding="utf-8")
        png_path.write_bytes(png_bytes)
        self._record_artifact(svg_path)
        self._record_artifact(png_path)

        svg_rel = svg_path.relative_to(self.workspace_root).as_posix()
        png_rel = png_path.relative_to(self.workspace_root).as_posix()
        payload = {
            "ok": True,
            "svg_path": svg_rel,
            "png_path": png_rel,
            "preset": rendered.get("preset"),
            "palette": rendered.get("palette"),
            "width_mm": rendered.get("width_mm"),
            "height_mm": rendered.get("height_mm"),
            "dpi": dpi,
            "svg_bytes": len(svg_text.encode("utf-8")),
            "png_bytes": len(png_bytes),
            "caption_suggestion": rendered.get("caption_suggestion") or "",
            "data_summary": rendered.get("data_summary") or {},
            "warnings": rendered.get("warnings") or [],
        }
        return json.dumps(payload, ensure_ascii=False, indent=2)

    async def _tool_run_self_healing_analysis(self, args: dict[str, Any]) -> str:
        raw_path = str(args.get("file_path") or "").strip()
        task_spec = args.get("task_spec")
        if not raw_path:
            raise ValueError("必须提供 file_path。")
        if not isinstance(task_spec, dict):
            raise ValueError("task_spec 必须是对象。")
        # Explicitly reject custom_script (only the 7 built-in deterministic task types are permitted)
        task_type = self_healing_repro._normalize_task_type(task_spec, allow_custom_script=False)
        max_repairs = max(0, min(int(args.get("max_repairs", 3)), 8))

        target = self._resolve_readable(raw_path)
        if not target.is_file() and "/" not in raw_path and "\\" not in raw_path:
            try:
                alt = resolve_safe_path(self.workspace_root, f"data/{raw_path}")
                if alt.is_file():
                    target = alt
            except ValueError:
                pass
        if not target.is_file():
            raise FileNotFoundError(f"工作区内找不到数据文件：{raw_path}")

        try:
            rel_display = target.resolve().relative_to(self.workspace_root).as_posix()
        except ValueError:
            rel_display = target.name

        try:
            report = await asyncio.to_thread(
                self_healing_repro.run_and_verify_repro,
                target,
                task_spec,
                max_repairs=max_repairs,
                allow_custom_script=False,
            )
        except RuntimeError as exc:
            return json.dumps(
                {
                    "ok": False,
                    "status": "failed",
                    "passed": False,
                    "task_type": task_type,
                    "file_path": rel_display,
                    "error": str(exc),
                    "diagnostics": {
                        "error_class": "python_runtime_unavailable",
                        "root_cause": str(exc),
                    },
                },
                ensure_ascii=False,
                indent=2,
            )

        profile = report.get("profile") or {}
        dual = report.get("dual_verification")
        repair_summary = [
            {
                "attempt": r.get("attempt"),
                "error_class": r.get("error_class"),
                "root_cause": r.get("root_cause"),
                "patch_summary": r.get("patch_summary"),
                "repair_source": r.get("repair_source"),
            }
            for r in (report.get("repair_log") or [])
        ]
        payload = {
            "ok": bool(report.get("passed")),
            "status": report.get("status"),
            "passed": bool(report.get("passed")),
            "task_type": report.get("task_type"),
            "file_path": rel_display,
            "dataset_sha256": report.get("dataset_sha256") or profile.get("sha256") or "",
            "profile_summary": {
                "n_rows": profile.get("n_rows"),
                "n_cols": profile.get("n_cols"),
                "column_names": profile.get("column_names") or [],
                "encoding": profile.get("encoding"),
                "delimiter": profile.get("delimiter"),
                "warning_count": len(profile.get("quality_warnings") or []),
            },
            "repair_attempts": int(report.get("repair_attempts") or 0),
            "repair_log_summary": repair_summary,
            "metrics": report.get("metrics") or (report.get("results") or {}).get("metrics") or {},
            "dual_verify": (
                {
                    "verdict": dual.get("verdict"),
                    "primary_algorithm": dual.get("primary_algorithm"),
                    "secondary_algorithm": dual.get("secondary_algorithm"),
                    "sha256_matched": dual.get("sha256_matched"),
                    "max_abs_diff": dual.get("max_abs_diff"),
                    "max_rel_diff": dual.get("max_rel_diff"),
                }
                if isinstance(dual, dict)
                else None
            ),
            "diagnostics": report.get("diagnostics"),
        }
        return json.dumps(payload, ensure_ascii=False, indent=2)

    async def _tool_audit_manuscript_citations(self, args: dict[str, Any]) -> str:
        paper_id = str(args.get("paper_id") or "").strip()
        if not paper_id:
            raise ValueError("必须提供 paper_id。")
        use_llm = bool(args.get("use_llm", False))
        paper = storage.get_paper_project(paper_id)
        if not paper:
            raise ValueError(f"找不到论文项目：{paper_id}")
        tex_source = str(paper.get("manuscript_tex") or "")
        bib_text = str(paper.get("references_bib") or "")
        cwd = Path(paper["cwd"]) if paper.get("cwd") else None
        if not tex_source.strip() and cwd:
            for candidate in ("main.tex", "manuscript.tex"):
                candidate_path = cwd / candidate
                if candidate_path.is_file():
                    tex_source = candidate_path.read_text(encoding="utf-8", errors="replace")
                    break
        if not bib_text.strip() and cwd:
            bib_path = cwd / "references.bib"
            if bib_path.is_file():
                bib_text = bib_path.read_text(encoding="utf-8", errors="replace")

        pid = str(paper.get("project_id") or self._effective_project_id())
        project_papers = storage.list_project_papers(pid, limit=500)
        paper_chunks_by_id = {
            str(p["id"]): storage.list_paper_chunks(pid, str(p["id"]))
            for p in project_papers
        }

        cfg = load_config()
        llm_judge_fn, is_local_only = claim_entailment.build_llm_citation_judge(
            cfg, use_llm=use_llm
        )

        report = await asyncio.to_thread(
            claim_entailment.audit_paper_citations,
            tex_source,
            bib_text,
            project_papers,
            paper_chunks_by_id,
            llm_judge_fn=llm_judge_fn,
            local_only=is_local_only,
        )
        claims = report.get("claims") or []
        contradicted = [
            {
                "line_no": c.get("line_no"),
                "cite_keys": c.get("cite_keys"),
                "claim_text": c.get("claim_text"),
                "rationale": c.get("rationale"),
                "mismatch_details": c.get("mismatch_details") or [],
            }
            for c in claims
            if c.get("verdict") == "contradicted"
        ]
        missing_fulltext = [
            {
                "line_no": c.get("line_no"),
                "cite_keys": c.get("cite_keys"),
                "claim_text": c.get("claim_text"),
                "verdict": c.get("verdict"),
                "rationale": c.get("rationale"),
            }
            for c in claims
            if c.get("verdict") in {"unverified_no_fulltext", "missing_bib_entry"}
        ]
        payload = {
            "ok": True,
            "paper_id": paper_id,
            "mode": report.get("mode"),
            "privacy_blocked_llm": bool(report.get("privacy_blocked_llm")),
            "summary": report.get("summary") or {},
            "contradicted_claims": contradicted,
            "missing_fulltext_claims": missing_fulltext,
            "claims": [
                {
                    "line_no": c.get("line_no"),
                    "cite_keys": c.get("cite_keys"),
                    "verdict": c.get("verdict"),
                    "confidence": c.get("confidence"),
                    "rationale": c.get("rationale"),
                }
                for c in claims
            ],
        }
        return json.dumps(payload, ensure_ascii=False, indent=2)

    def _tool_search_research_crystals(self, args: dict[str, Any]) -> str:
        if self.isolated:
            raise ValueError("盲审隔离模式禁止访问科研结晶库。")
        pid = self._effective_project_id()
        query = str(args.get("query") or "").strip()
        crystal_type = str(args.get("crystal_type") or "").strip() or None
        limit = max(1, min(20, int(args.get("limit") or 8)))
        items = crystals_mod.recall_crystals(
            pid,
            q=query,
            limit=limit,
            increment_usage=True,
            crystal_type=crystal_type,
        )
        payload = {
            "ok": True,
            "project_id": pid,
            "query": query,
            "count": len(items),
            "crystals": [
                {
                    "id": c["id"],
                    "uri": f"probelab://crystal/{c['id']}",
                    "title": c["title"],
                    "crystal_type": c["crystal_type"],
                    "source_kind": c["source_kind"],
                    "source_origin_label": c["source_origin_label"],
                    "content": c["content"],
                    "evidence_quote": c.get("evidence_quote") or "",
                    "source_label": c.get("source_label") or "",
                    "citation_key": c.get("citation_key") or "",
                    "pinned": bool(c.get("pinned")),
                    "tags": c.get("tags") or [],
                }
                for c in items
            ],
        }
        return json.dumps(payload, ensure_ascii=False, indent=2)

    def _tool_save_research_crystal(self, args: dict[str, Any]) -> str:
        if self.isolated:
            raise ValueError("盲审隔离模式禁止访问科研结晶库。")
        pid = self._effective_project_id()
        title = str(args.get("title") or "").strip()
        content = str(args.get("content") or "").strip()
        if not title:
            raise ValueError("科研结晶 title 不能为空。")
        if not content:
            raise ValueError("科研结晶 content 不能为空。")
        # Academic rigor redline: AI tool writes ALWAYS enter `status='candidate'` pending human review.
        crystal = crystals_mod.create_crystal(
            project_id=pid,
            scope=str(args.get("scope") or "project"),
            crystal_type=str(args.get("crystal_type") or "insight"),
            status="candidate",
            source_kind=str(args.get("source_kind") or "research_note"),
            title=title,
            content=content,
            evidence_quote=str(args.get("evidence_quote") or ""),
            source_uri=str(args.get("source_uri") or ""),
            source_label=str(args.get("source_label") or "AI 工具候选沉淀"),
            citation_key=str(args.get("citation_key") or ""),
            tags=args.get("tags") if isinstance(args.get("tags"), list) else [],
            pinned=False,
            auto_recall=True,
        )
        payload = {
            "ok": True,
            "crystal": crystal,
            "uri": f"probelab://crystal/{crystal['id']}",
            "review_required": True,
            "review_notice": (
                "已保存为待人工核验候选结晶（status='candidate'）。"
                "在研究员显式核验设为 verified 之前，该条目不会自动注入后续 Agent 上下文。"
            ),
        }
        return json.dumps(payload, ensure_ascii=False, indent=2)
