"""Round 8: Pure-Python zero-LLM pre-submission manuscript quality gate.

Runs 6 deterministic checks backed solely by regex parsing and SQLite queries
(zero LLM calls, zero outbound HTTP requests):
1. ``dangling_citations``: ``\\cite{}`` keys missing from ``references.bib`` / ``project_papers``
2. ``broken_figure_refs``: ``\\ref{fig:...}`` references missing from ``paper_figures`` / ``\\label{fig:...}``
3. ``incomplete_bibliography``: cited entries missing key metadata (< 2/3 of title/year/authors)
4. ``unverified_crystals``: manuscript references to ``candidate`` or invalidated research crystals
5. ``stale_lineage``: unacknowledged stale upstream lineage edges in the project
6. ``sensitive_leak``: local absolute paths (Windows/POSIX) or API key / Bearer token prefixes
"""
from __future__ import annotations

import re
from typing import Any

from .. import crystals as crystals_mod
from .. import storage
from ..db import analysis_lineage, pdf_citations_jobs
from . import claim_entailment

_FIG_REF_RE = re.compile(
    r"\\(?:ref|autoref|cref|Cref|pageref)\{(fig:[^}]+)\}"
)
_FIG_LABEL_RE = re.compile(r"\\label\{(fig:[^}]+)\}")
_CRYSTAL_URI_RE = re.compile(r"probelab://crystal/(cry_[A-Za-z0-9_]+)")
_CRYSTAL_BARE_ID_RE = re.compile(r"\b(cry_[0-9a-f]{6,32})\b")

# Privacy & secret leak patterns
_WIN_ABS_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_])[A-Za-z]:(?:\\|/)[^\s\"'<>|{}()\[\],;]{2,}"
)
_POSIX_ABS_PATH_RE = re.compile(
    r"(?<![A-Za-z0-9_])/(?:Users|home|root|private/var)/[^\s\"'<>|{}()\[\],;]+"
)
_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    # P1: 补充 OpenAI sk-[A-Za-z0-9_-]{20,} / sk-proj- 密钥检出规则
    ("api_key_sk", re.compile(r"\bsk-(?:proj-|ant-|live-|test-)?[A-Za-z0-9_\-]{6,}\b")),
    ("bearer_token", re.compile(r"\bBearer\s+[A-Za-z0-9_\-\.=]{8,}\b", re.IGNORECASE)),
    ("github_token", re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{12,}\b")),
    ("google_api_key", re.compile(r"\bAIza[0-9A-Za-z\-_]{20,}\b")),
    ("aws_access_key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
)


def _strip_comments_and_bib(tex: str) -> list[tuple[int, str]]:
    """Return ``(1_based_line_no, uncommented_body_line)`` excluding ``%`` comments and bibliography."""
    lines = str(tex or "").splitlines()
    has_begin_doc = any(
        claim_entailment._BEGIN_DOC_RE.search(claim_entailment._strip_tex_comment_preserve_line(ln))
        for ln in lines
    )
    in_body = not has_begin_doc
    in_bib = False
    out: list[tuple[int, str]] = []
    for line_no, raw in enumerate(lines, start=1):
        clean = claim_entailment._strip_tex_comment_preserve_line(raw)
        if not in_body:
            if claim_entailment._BEGIN_DOC_RE.search(clean):
                in_body = True
            continue
        if claim_entailment._END_DOC_RE.search(clean):
            break
        if claim_entailment._BEGIN_BIB_RE.search(clean):
            in_bib = True
            continue
        if claim_entailment._END_BIB_RE.search(clean):
            in_bib = False
            continue
        if in_bib:
            continue
        out.append((line_no, clean))
    return out


def _collect_sections_text(paper: dict[str, Any]) -> str:
    sections = paper.get("sections")
    if not isinstance(sections, dict):
        return ""
    parts: list[str] = []
    for val in sections.values():
        if isinstance(val, str) and val.strip():
            parts.append(val)
        elif isinstance(val, dict):
            for sub in ("content", "text", "body"):
                if isinstance(val.get(sub), str) and val[sub].strip():
                    parts.append(val[sub])
    return "\n\n".join(parts)


def _mask_secret_preview(raw: str, leak_type: str) -> str:
    val = str(raw or "").strip()
    if leak_type == "bearer_token":
        return "Bearer ***"
    if len(val) <= 8:
        return val[:3] + "***"
    return f"{val[:4]}***{val[-2:]}"


def _mask_path_preview(raw: str) -> str:
    val = str(raw or "").strip()
    if len(val) <= 48:
        return val
    return val[:24] + "..." + val[-16:]


def _check_dangling_citations(
    body_lines: list[tuple[int, str]],
    bib_entries: dict[str, dict[str, Any]],
    project_papers: list[dict[str, Any]],
    bib_text: str,
) -> tuple[dict[str, Any], list[str], dict[str, dict[str, Any]]]:
    cited_order: list[str] = []
    cite_lines: dict[str, list[int]] = {}
    for line_no, line in body_lines:
        for key in claim_entailment._extract_cite_keys_from_text(line):
            if key not in cite_lines:
                cited_order.append(key)
                cite_lines[key] = []
            if line_no not in cite_lines[key]:
                cite_lines[key].append(line_no)

    resolution = claim_entailment.resolve_cite_keys_to_library(cited_order, bib_text, project_papers)
    papers_by_bibkey = {
        str(p.get("bibtex_key") or "").strip(): p
        for p in project_papers
        if str(p.get("bibtex_key") or "").strip()
    }

    missing_items: list[dict[str, Any]] = []
    unmapped_items: list[dict[str, Any]] = []
    for key in cited_order:
        in_bib = key in bib_entries
        in_lib_by_key = key in papers_by_bibkey
        res = resolution.get(key) or {}
        in_lib_resolved = res.get("status") in {"mapped_with_fulltext", "mapped_abstract_only"}
        if not in_bib:
            missing_items.append(
                {
                    "bib_key": key,
                    "lines": cite_lines.get(key, []),
                    "in_project_papers": in_lib_by_key,
                    "reason": "missing_in_bib" if in_lib_by_key else "missing_in_bib_and_library",
                }
            )
        elif project_papers and not (in_lib_by_key or in_lib_resolved):
            unmapped_items.append(
                {
                    "bib_key": key,
                    "lines": cite_lines.get(key, []),
                    "in_project_papers": False,
                    "reason": "unmapped_in_project_papers",
                }
            )

    if missing_items:
        check = {
            "code": "dangling_citations",
            "category": "citations",
            "severity": "block",
            "title": "正文悬空引用检查",
            "detail": f"检测到 {len(missing_items)} 个正文 \\cite{{}} 引文键缺失于 references.bib。",
            "items": missing_items + unmapped_items,
        }
    elif unmapped_items:
        check = {
            "code": "dangling_citations",
            "category": "citations",
            "severity": "warn",
            "title": "正文悬空引用检查",
            "detail": f"正文 {len(unmapped_items)} 个引文键存在于 .bib 但未在项目文献库中匹配到对应文献。",
            "items": unmapped_items,
        }
    else:
        check = {
            "code": "dangling_citations",
            "category": "citations",
            "severity": "pass",
            "title": "正文悬空引用检查",
            "detail": (
                f"正文全部 {len(cited_order)} 个引文键均已在参考文献库中解析。"
                if cited_order
                else "正文暂未包含 \\cite{} 引文命令。"
            ),
            "items": [],
        }
    return check, cited_order, resolution


def _check_broken_figure_refs(
    body_lines: list[tuple[int, str]],
    paper_figures: list[dict[str, Any]],
) -> dict[str, Any]:
    valid_labels: set[str] = {
        str(fig.get("label") or "").strip()
        for fig in paper_figures
        if str(fig.get("label") or "").strip()
    }
    for _line_no, line in body_lines:
        for m in _FIG_LABEL_RE.finditer(line):
            lbl = m.group(1).strip()
            if lbl:
                valid_labels.add(lbl)

    broken: list[dict[str, Any]] = []
    seen_refs: set[str] = set()
    ref_count = 0
    for line_no, line in body_lines:
        for m in _FIG_REF_RE.finditer(line):
            ref_lbl = m.group(1).strip()
            if not ref_lbl:
                continue
            ref_count += 1
            if ref_lbl not in valid_labels and ref_lbl not in seen_refs:
                seen_refs.add(ref_lbl)
                broken.append({"ref": ref_lbl, "line_no": line_no})

    if broken:
        return {
            "code": "broken_figure_refs",
            "category": "figures",
            "severity": "block",
            "title": "图表交叉引用检查",
            "detail": f"检测到 {len(broken)} 处 \\ref{{fig:...}} 指向不存在的图件标签。",
            "items": broken,
        }
    return {
        "code": "broken_figure_refs",
        "category": "figures",
        "severity": "pass",
        "title": "图表交叉引用检查",
        "detail": (
            f"正文全部 {ref_count} 处图表交叉引用均有效。"
            if ref_count
            else "正文暂未包含 \\ref{fig:...} 图表交叉引用。"
        ),
        "items": [],
    }


def _check_incomplete_bibliography(
    cited_keys: list[str],
    bib_entries: dict[str, dict[str, Any]],
    resolution: dict[str, dict[str, Any]],
    project_papers: list[dict[str, Any]],
) -> dict[str, Any]:
    papers_by_id = {str(p.get("id") or ""): p for p in project_papers}
    papers_by_bibkey = {
        str(p.get("bibtex_key") or "").strip(): p
        for p in project_papers
        if str(p.get("bibtex_key") or "").strip()
    }

    keys_to_inspect = list(cited_keys) if cited_keys else list(bib_entries.keys())
    incomplete: list[dict[str, Any]] = []
    inspected = 0

    for key in keys_to_inspect:
        entry = bib_entries.get(key)
        res = resolution.get(key) or {}
        paper = papers_by_id.get(str(res.get("paper_id") or "")) or papers_by_bibkey.get(key)
        if entry is None and paper is None:
            # Already reported by dangling_citations
            continue
        inspected += 1

        title = str((entry or {}).get("title") or (paper or {}).get("title") or "").strip()
        year = (entry or {}).get("year")
        if year is None and paper is not None:
            year = paper.get("year")
        authors_raw = (entry or {}).get("author") or ""
        paper_authors = (paper or {}).get("authors") or []
        has_authors = bool(str(authors_raw).strip()) or (
            isinstance(paper_authors, list) and any(str(a or "").strip() for a in paper_authors)
        )
        has_title = bool(title)
        has_year = year is not None and str(year).strip() != ""

        present: list[str] = []
        missing: list[str] = []
        for fname, ok in (("title", has_title), ("year", has_year), ("authors", has_authors)):
            (present if ok else missing).append(fname)

        if len(present) < 2:
            incomplete.append(
                {
                    "bib_key": key,
                    "present_fields": present,
                    "missing_fields": missing,
                    "completeness": f"{len(present)}/3",
                }
            )

    if incomplete:
        return {
            "code": "incomplete_bibliography",
            "category": "bibliography",
            "severity": "warn",
            "title": "参考文献元数据完整性检查",
            "detail": f"检测到 {len(incomplete)} 条引用文献缺少关键元数据（title/year/authors 完整度低于 2/3）。",
            "items": incomplete,
        }
    return {
        "code": "incomplete_bibliography",
        "category": "bibliography",
        "severity": "pass",
        "title": "参考文献元数据完整性检查",
        "detail": (
            f"已核查 {inspected} 条引用文献，关键字段（title/year/authors）均满足 ≥ 2/3。"
            if inspected
            else "暂无可核查的参考文献元数据条目。"
        ),
        "items": [],
    }


def _check_unverified_crystals(
    project_id: str,
    paper_id: str,
    paper_figures: list[dict[str, Any]],
    scan_texts: list[str],
) -> dict[str, Any]:
    referenced_ids: list[str] = []
    seen: set[str] = set()

    def _add(cid: str) -> None:
        clean = str(cid or "").strip()
        if clean and clean not in seen:
            seen.add(clean)
            referenced_ids.append(clean)

    for text in scan_texts:
        if not text:
            continue
        for m in _CRYSTAL_URI_RE.finditer(text):
            _add(m.group(1))
        for m in _CRYSTAL_BARE_ID_RE.finditer(text):
            _add(m.group(1))

    target_ids = {paper_id, *(str(f.get("id") or "") for f in paper_figures if f.get("id"))}
    for edge in analysis_lineage.list_lineage_edges_for_targets(
        project_id, source_kind="crystal", target_ids=target_ids
    ):
        _add(str(edge.get("source_id") or ""))

    flagged: list[dict[str, Any]] = []
    for cid in referenced_ids:
        try:
            cry = crystals_mod.get_crystal(cid)
        except Exception as exc:
            # P1: 对 get_crystal 异常记录 warning 而非静默跳过
            logger.warning("Failed to get crystal %s: %s", cid, exc)
            flagged.append(
                {
                    "crystal_id": cid,
                    "title": "",
                    "status": "error",
                    "verification_invalidated": False,
                    "verification_invalidated_reason": "get_crystal_failed",
                }
            )
            continue
        if not cry:
            flagged.append(
                {
                    "crystal_id": cid,
                    "title": "",
                    "status": "missing",
                    "verification_invalidated": False,
                    "verification_invalidated_reason": "crystal_not_found",
                }
            )
            continue
        invalidated = bool(cry.get("verification_invalidated")) or bool(
            str(cry.get("verification_invalidated_reason") or "").strip()
        )
        if cry.get("status") != "verified" or invalidated:
            flagged.append(
                {
                    "crystal_id": cid,
                    "title": str(cry.get("title") or ""),
                    "status": str(cry.get("status") or ""),
                    "verification_invalidated": invalidated,
                    "verification_invalidated_reason": str(
                        cry.get("verification_invalidated_reason") or ""
                    ),
                }
            )

    if flagged:
        return {
            "code": "unverified_crystals",
            "category": "crystals",
            "severity": "block",
            "title": "未核验科研结晶引用检查",
            "detail": f"正文或血缘中引用了 {len(flagged)} 条未核验（candidate）或核验已失效的科研结晶。",
            "items": flagged,
        }
    return {
        "code": "unverified_crystals",
        "category": "crystals",
        "severity": "pass",
        "title": "未核验科研结晶引用检查",
        "detail": (
            f"引用的全部 {len(referenced_ids)} 条科研结晶均为已核验有效版本。"
            if referenced_ids
            else "正文未引用待核验或失效的科研结晶。"
        ),
        "items": [],
    }


def _check_stale_lineage(project_id: str) -> dict[str, Any]:
    stale_edges = analysis_lineage.list_stale_lineage(project_id)
    if stale_edges:
        items = [
            {
                "edge_id": e["id"],
                "source_kind": e["source_kind"],
                "source_id": e["source_id"],
                "source_label": e["source_label"],
                "target_kind": e["target_kind"],
                "target_id": e["target_id"],
                "target_label": e["target_label"],
                "reason": e["reason"],
            }
            for e in stale_edges
        ]
        return {
            "code": "stale_lineage",
            "category": "lineage",
            "severity": "warn",
            "title": "上游数据/分析血缘时效检查",
            "detail": f"项目存在 {len(items)} 条未确认的过期（stale）上游血缘依赖，建议复核并重新生成或确认。",
            "items": items,
        }
    return {
        "code": "stale_lineage",
        "category": "lineage",
        "severity": "pass",
        "title": "上游数据/分析血缘时效检查",
        "detail": "项目全部上下游血缘边均处于同步状态，无过期依赖。",
        "items": [],
    }


def _check_sensitive_leaks(fields_to_scan: list[tuple[str, str]]) -> dict[str, Any]:
    leaks: list[dict[str, Any]] = []
    seen: set[tuple[str, str, int, str]] = set()

    for field_name, content in fields_to_scan:
        if not content:
            continue
        for line_no, line in enumerate(str(content).splitlines(), start=1):
            for m in _WIN_ABS_PATH_RE.finditer(line):
                preview = _mask_path_preview(m.group(0))
                sig = (field_name, "local_abs_path", line_no, preview)
                if sig not in seen:
                    seen.add(sig)
                    leaks.append(
                        {
                            "field": field_name,
                            "leak_type": "local_abs_path",
                            "line_no": line_no,
                            "preview": preview,
                        }
                    )
            for m in _POSIX_ABS_PATH_RE.finditer(line):
                preview = _mask_path_preview(m.group(0))
                sig = (field_name, "local_abs_path", line_no, preview)
                if sig not in seen:
                    seen.add(sig)
                    leaks.append(
                        {
                            "field": field_name,
                            "leak_type": "local_abs_path",
                            "line_no": line_no,
                            "preview": preview,
                        }
                    )
            for leak_type, pattern in _SECRET_PATTERNS:
                for m in pattern.finditer(line):
                    preview = _mask_secret_preview(m.group(0), leak_type)
                    sig = (field_name, leak_type, line_no, preview)
                    if sig not in seen:
                        seen.add(sig)
                        leaks.append(
                            {
                                "field": field_name,
                                "leak_type": leak_type,
                                "line_no": line_no,
                                "preview": preview,
                            }
                        )

    if leaks:
        return {
            "code": "sensitive_leak",
            "category": "privacy_security",
            "severity": "block",
            "title": "本机路径与密钥泄漏检查",
            "detail": f"检测到 {len(leaks)} 处疑似本机绝对路径或 API 密钥/令牌前缀，投稿前必须脱敏清除。",
            "items": leaks,
        }
    return {
        "code": "sensitive_leak",
        "category": "privacy_security",
        "severity": "pass",
        "title": "本机路径与密钥泄漏检查",
        "detail": "正文及元数据未检出本机绝对路径或密钥前缀泄漏。",
        "items": [],
    }


def run_paper_quality_gate(
    paper_id: str,
    *,
    project_id: str | None = None,
) -> dict[str, Any]:
    """Run all 6 pure-Python zero-LLM pre-submission quality checks for a paper project."""
    pid_filter = str(project_id or "").strip()
    paper = storage.get_paper_project(str(paper_id or "").strip())
    if not paper:
        raise LookupError(f"找不到论文项目：{paper_id}")

    paper_project_id = str(paper.get("project_id") or "default")
    if pid_filter and pid_filter != "all" and paper_project_id != pid_filter:
        raise PermissionError("无权跨项目执行其他项目的投稿质检。")

    manuscript_tex = str(paper.get("manuscript_tex") or "")
    sections_text = _collect_sections_text(paper)
    effective_body = manuscript_tex if manuscript_tex.strip() else sections_text
    body_lines = _strip_comments_and_bib(effective_body)

    bib_text = str(paper.get("references_bib") or "")
    bib_entries = claim_entailment.parse_bibtex_entries(bib_text)
    project_papers = pdf_citations_jobs.list_all_project_papers(paper_project_id)
    paper_figures = list(paper.get("figures") or [])

    # 1. Dangling \cite{}
    c1, cited_keys, resolution = _check_dangling_citations(
        body_lines, bib_entries, project_papers, bib_text
    )
    # 2. Broken \ref{fig:...}
    c2 = _check_broken_figure_refs(body_lines, paper_figures)
    # 3. Incomplete bibliography metadata (< 2/3 of title/year/authors)
    c3 = _check_incomplete_bibliography(cited_keys, bib_entries, resolution, project_papers)
    # 4. Unverified or invalidated crystals
    crystal_scan_texts = [
        "\n".join(line for _, line in body_lines),
        str(paper.get("abstract_notes") or ""),
        sections_text,
    ]
    c4 = _check_unverified_crystals(
        paper_project_id, paper["id"], paper_figures, crystal_scan_texts
    )
    # 5. Stale upstream lineage edges
    c5 = _check_stale_lineage(paper_project_id)
    # 6. Local absolute paths or secret/API key prefixes
    leak_fields: list[tuple[str, str]] = [
        ("manuscript_tex", manuscript_tex),
        ("references_bib", bib_text),
        ("title", str(paper.get("title") or "")),
        ("authors", str(paper.get("authors") or "")),
        ("abstract_notes", str(paper.get("abstract_notes") or "")),
        ("sections", sections_text),
    ]
    for fig in paper_figures:
        lbl = str(fig.get("label") or fig.get("id") or "figure")
        leak_fields.append((f"figure:{lbl}:title", str(fig.get("title") or "")))
        leak_fields.append((f"figure:{lbl}:caption", str(fig.get("caption") or "")))
    c6 = _check_sensitive_leaks(leak_fields)

    checks = [c1, c2, c3, c4, c5, c6]
    passed = sum(1 for c in checks if c["severity"] == "pass")
    warnings = sum(1 for c in checks if c["severity"] == "warn")
    blockers = sum(1 for c in checks if c["severity"] == "block")
    verdict = "block" if blockers > 0 else ("warn" if warnings > 0 else "pass")

    return {
        "paper_id": paper["id"],
        "project_id": paper_project_id,
        "verdict": verdict,
        "summary": {
            "passed": passed,
            "warnings": warnings,
            "blockers": blockers,
        },
        "checks": checks,
    }
