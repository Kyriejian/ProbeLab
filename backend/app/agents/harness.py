"""Round 5A: Alma-Inspired Scientific Research Harness Primitives.

Provides:
1. Unified Scientific `@` Reference Graph (`probelab://kind/id`): search & resolve
   files, knowledge cards, papers, figures, brainstorms, threads, CLI agents, and skills.
2. Herdr-Style Multi-Agent Dispatch Monitor (`needs_input` / `working` / `recent_done`).
3. Live Context Window Estimator for the Composer Context Usage Ring.
4. Ephemeral Side Chat (`Ctrl+Alt+S`) carrying current thread context without polluting it.
5. Workspace Changes / Git Diff inspector for the right-hand Artifact Sidebar.
"""
from __future__ import annotations

import re
import subprocess
import time
from pathlib import Path
from typing import Any

from .. import crystals as crystals_mod
from .. import storage
from ..config import load_config, resolve_model_profile, resolve_tool_model
from ..files.workspace_fs import list_workspace_tree, read_workspace_file, resolve_safe_path
from ..skills.manager import get_skill_detail, list_all_skills
from ..sse.bus import event_bus
from . import brainstorm as bs_mod
from . import cli_agents, project_hub
from .llm_client import complete_chat
from .privacy import PrivacyBlockedError, is_local_url

REF_TOKEN_RE = re.compile(r"@\[((?:(?!@\[)[^\r\n]){1,256}?)\]\(probelab://([a-z_]+)/([^)\r\n]+)\)")


def _estimate_tokens(text: str) -> int:
    """Fast bilingual (CJK + Latin) token estimator (~1.8 chars/token for CJK, ~4 for ASCII)."""
    if not text:
        return 0
    cjk = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    other = len(text) - cjk
    return max(1, int(cjk * 0.65 + other * 0.27))


def search_references(
    *,
    project_id: str = "default",
    conversation_id: str = "",
    query: str = "",
    kind: str = "all",
    limit: int = 28,
) -> list[dict[str, Any]]:
    """Search scientific objects across ProbeLab for Alma-style `@` reference completion."""
    pid = project_hub.resolve_project_id(project_id, strict=False)
    q = (query or "").strip().lower()
    want = (kind or "all").strip().lower()
    results: list[dict[str, Any]] = []

    def _match(label: str, subtitle: str = "") -> bool:
        if not q:
            return True
        return q in f"{label} {subtitle}".lower()

    # 1. Knowledge Metabolism Cards (confirmed/active only — exclude unreviewed candidates & rejected cards)
    if want in {"all", "knowledge"}:
        for kc in project_hub.list_active_verified_cards(pid, limit=30):
            lbl = kc["title"][:64]
            sub = f"{kc['card_type']} · {kc.get('summary', '')[:70]}"
            if _match(lbl, sub):
                results.append(
                    {
                        "uri": f"probelab://knowledge/{kc['id']}",
                        "kind": "knowledge",
                        "label": lbl,
                        "subtitle": sub,
                        "badge": "避坑" if kc["card_type"] == "failure_lesson" else ("已确认结论" if kc["card_type"] == "verified_finding" else "知识卡"),
                        "pinned": bool(kc.get("pinned")),
                    }
                )

    # 2. Workspace Files (active conversation or project cwd)
    if want in {"all", "file"}:
        cwd: Path | None = None
        if conversation_id:
            conv = storage.get_conversation(conversation_id)
            if conv and conv.get("cwd"):
                cwd = Path(conv["cwd"])
        if cwd is None:
            proj = storage.get_project(pid)
            if proj and proj.get("cwd"):
                cwd = Path(proj["cwd"])
        if cwd and cwd.is_dir():
            try:
                items = list_workspace_tree(cwd, "")
                # Also peek 1 level into common subdirs (paper, data, figures)
                flat: list[dict[str, Any]] = []
                for it in items:
                    if it.get("is_dir"):
                        if it["name"] in {"paper", "data", "figures", "materials", "runs"}:
                            try:
                                for sub_it in list_workspace_tree(cwd, it["path"])[:12]:
                                    if not sub_it.get("is_dir"):
                                        flat.append(sub_it)
                            except Exception:
                                pass
                    else:
                        flat.append(it)
                for f in flat[:24]:
                    rel = str(f["path"])
                    sub = f"{f.get('preview_kind', 'file')} · {f.get('size', 0)} B"
                    if _match(rel, sub):
                        scope = conversation_id or f"proj:{pid}"
                        results.append(
                            {
                                "uri": f"probelab://file/{scope}/{rel}",
                                "kind": "file",
                                "label": rel,
                                "subtitle": sub,
                                "badge": "文件",
                            }
                        )
            except Exception:
                pass

    # 3. Paper Studio 2.0 Manuscripts & Figures
    if want in {"all", "paper", "figure"}:
        for p_sum in storage.list_paper_projects(project_id=pid)[:10]:
            paper = storage.get_paper_project(p_sum["id"]) or p_sum
            if want in {"all", "paper"}:
                lbl = paper["title"][:60]
                sub = f"{paper.get('venue_id', '')} · {len(paper.get('figures') or [])} 图"
                if _match(lbl, sub):
                    results.append(
                        {
                            "uri": f"probelab://paper/{paper['id']}",
                            "kind": "paper",
                            "label": lbl,
                            "subtitle": sub,
                            "badge": "论文",
                        }
                    )
            if want in {"all", "figure"}:
                for fig in (paper.get("figures") or [])[:8]:
                    flbl = f"Fig.{fig['order_index']} {fig.get('title') or fig['label']}"[:60]
                    fsub = f"{fig['label']} · {paper['title'][:30]}"
                    if _match(flbl, fsub):
                        results.append(
                            {
                                "uri": f"probelab://figure/{paper['id']}/{fig['id']}",
                                "kind": "figure",
                                "label": flbl,
                                "subtitle": fsub,
                                "badge": "图件",
                            }
                        )

    # 4. Brainstorm Studio Sessions
    if want in {"all", "brainstorm"}:
        for sess in bs_mod.list_sessions(project_id=pid)[:10]:
            lbl = sess["title"][:60]
            sub = f"阶段 {sess.get('stage', '')} · {len(sess.get('directions') or [])} 方向"
            if _match(lbl, sub):
                results.append(
                    {
                        "uri": f"probelab://brainstorm/{sess['id']}",
                        "kind": "brainstorm",
                        "label": lbl,
                        "subtitle": sub,
                        "badge": "头脑风暴",
                    }
                )

    # 5. Conversations / Threads
    if want in {"all", "thread"}:
        for c in storage.list_conversations(project_id=pid)[:15]:
            if c["id"] == conversation_id:
                continue
            lbl = c["title"][:60]
            sub = f"{c.get('workflow_mode', 'auto_pilot')} · {c.get('status', 'idle')}"
            if _match(lbl, sub):
                results.append(
                    {
                        "uri": f"probelab://thread/{c['id']}",
                        "kind": "thread",
                        "label": lbl,
                        "subtitle": sub,
                        "badge": "会话",
                    }
                )

    # 6. CLI Agents
    if want in {"all", "cli"}:
        for ag in cli_agents.list_detected_agents(force_refresh=False):
            lbl = ag["name"]
            sub = f"{ag['kind']} · {'本机就绪' if ag.get('detected') else '未安装'}"
            if _match(lbl, sub):
                results.append(
                    {
                        "uri": f"probelab://cli/{ag['id']}",
                        "kind": "cli",
                        "label": lbl,
                        "subtitle": sub,
                        "badge": "CLI",
                    }
                )

    # 7. Enabled Scientific Skills
    if want in {"all", "skill"}:
        for sk in list_all_skills(include_body=False):
            if not sk.get("enabled"):
                continue
            lbl = f"/{sk['slug']}"
            sub = str(sk.get("description") or "")[:72]
            if _match(lbl, sub):
                results.append(
                    {
                        "uri": f"probelab://skill/{sk['slug']}",
                        "kind": "skill",
                        "label": lbl,
                        "subtitle": sub,
                        "badge": "技能",
                    }
                )

    # 8. Research Missions (Round 5C)
    if want in {"all", "mission"}:
        for m in storage.list_missions(project_id=pid)[:8]:
            prog = m.get("progress") or {}
            lbl = m["title"][:60]
            sub = f"冲刺 {prog.get('passed', 0)}/{prog.get('total', 0)} · {m.get('status', 'active')}"
            if _match(lbl, sub):
                results.append(
                    {
                        "uri": f"probelab://mission/{m['id']}",
                        "kind": "mission",
                        "label": lbl,
                        "subtitle": sub,
                        "badge": "冲刺",
                    }
                )

    # 9. Scientific Plans / Plan Weave (Round 5C)
    if want in {"all", "plan"}:
        for pl in storage.list_research_plans(project_id=pid)[:8]:
            st = pl.get("stats") or {}
            lbl = pl["title"][:60]
            sub = f"v{pl.get('version', 1)} · {st.get('passed_blocks', 0)}/{st.get('total_blocks', 0)} 块 · {st.get('open_annotations', 0)} 待批注"
            if _match(lbl, sub):
                results.append(
                    {
                        "uri": f"probelab://plan/{pl['id']}",
                        "kind": "plan",
                        "label": lbl,
                        "subtitle": sub,
                        "badge": "方案",
                    }
                )

    # 10. Project Literature Library Papers (Round 4)
    if want in {"all", "library_paper"}:
        for lp in storage.list_project_papers(pid, limit=30):
            lbl = str(lp.get("title") or "未命名文献")[:64]
            authors = lp.get("authors") or []
            au_short = f"{authors[0]} 等" if len(authors) > 1 else (str(authors[0]) if authors else "")
            meta_bits = [bit for bit in (au_short, str(lp.get("year") or ""), str(lp.get("doi") or lp.get("journal") or "")) if bit]
            pages = int(lp.get("fulltext_pages") or 0)
            if pages > 0:
                meta_bits.append(f"{pages} 页全文")
            sub = " · ".join(meta_bits)[:96]
            if _match(lbl, f"{sub} {' '.join(str(a) for a in authors[:3])}"):
                results.append(
                    {
                        "uri": f"probelab://library_paper/{lp['id']}",
                        "kind": "library_paper",
                        "label": lbl,
                        "subtitle": sub or str(lp.get("fulltext_status") or "题录"),
                        "badge": "文献库",
                    }
                )

    # 11. Project Research Hypotheses (Round 4)
    if want in {"all", "hypothesis"}:
        for hyp in storage.list_research_hypotheses(pid, limit=25):
            lbl = str(hyp.get("title") or "未命名假说")[:64]
            sub = f"状态:{hyp.get('status', 'draft')} · 反查新:{hyp.get('novelty_verdict', 'unchecked')} · {str(hyp.get('hypothesis_statement') or '')[:60]}"
            if _match(lbl, sub):
                results.append(
                    {
                        "uri": f"probelab://hypothesis/{hyp['id']}",
                        "kind": "hypothesis",
                        "label": lbl,
                        "subtitle": sub,
                        "badge": "假说",
                    }
                )

    # 12. Verified Research Crystals (Round 7 — strictly verified; distinguishes internal vs literature quote)
    if want in {"all", "crystal"}:
        for cry in crystals_mod.list_crystals(project_id=pid, status="verified", limit=30):
            lbl = str(cry.get("title") or "科研结晶")[:64]
            origin_lbl = "文献摘录" if cry.get("source_kind") == "literature_quote" else "内部结晶"
            sub = f"{origin_lbl} · {cry.get('crystal_type', 'insight')} · {str(cry.get('content') or '')[:64]}"
            if _match(lbl, f"{sub} {' '.join(str(t) for t in (cry.get('tags') or []))}"):
                results.append(
                    {
                        "uri": f"probelab://crystal/{cry['id']}",
                        "kind": "crystal",
                        "label": lbl,
                        "subtitle": sub,
                        "badge": origin_lbl,
                        "source_kind": str(cry.get("source_kind") or "research_note"),
                        "source_origin_label": origin_lbl,
                        "origin_type": "literature" if cry.get("source_kind") == "literature_quote" else "internal",
                        "citation_key": str(cry.get("citation_key") or ""),
                        "pinned": bool(cry.get("pinned")),
                    }
                )

    cap = max(1, min(60, int(limit)))
    if want == "all" and len(results) > cap:
        # Preserve the existing order within each group, reserving a slot for new types.
        reserved = []
        for category in ("crystal", "library_paper", "hypothesis"):
            first = next((row for row in results if row["kind"] == category), None)
            if first:
                reserved.append(first)
        results = reserved + [row for row in results if row not in reserved]
    return results[:cap]


def resolve_reference(uri: str, *, full: bool = False) -> dict[str, Any] | None:
    """Resolve a `probelab://kind/id` URI into structured context for the agent or UI."""
    m = re.match(r"^probelab://([a-z_]+)/(.+)$", (uri or "").strip())
    if not m:
        return None
    kind, ident = m.group(1), m.group(2)

    if kind == "knowledge":
        kc = storage.get_knowledge_card(ident)
        if not kc:
            return None
        status_note = ""
        if kc.get("status") == "candidate" or (kc.get("card_type") == "verified_finding" and kc.get("review_state") == "pending"):
            status_note = " [未审核候选 — 非已验证结论]"
        elif kc.get("status") == "rejected" or kc.get("review_state") == "rejected":
            status_note = " [已驳回 — 不可作为有效证据]"
        body = f"类型：{kc['card_type']}{status_note} | 置信度：{int(kc['confidence'] * 100)}%\n摘要：{kc['summary']}"
        if kc.get("avoid_rule"):
            body += f"\n避坑约束：{kc['avoid_rule']}"
        if full and kc.get("evidence"):
            body += f"\n证据溯源：{kc['evidence']}"
        return {"uri": uri, "kind": kind, "label": kc["title"], "summary": kc["summary"][:220], "content": body}

    if kind == "file":
        parts = ident.split("/", 1)
        if len(parts) != 2:
            return None
        scope, rel = parts
        base_dir: Path | None = None
        if scope.startswith("proj:"):
            proj = storage.get_project(scope[5:])
            if proj:
                base_dir = Path(proj["cwd"])
        else:
            conv = storage.get_conversation(scope)
            if conv:
                base_dir = Path(conv["cwd"])
        if not base_dir:
            return None
        try:
            data = read_workspace_file(base_dir, rel)
            txt = str(data.get("content") or "")
            cap = 4500 if full else 1400
            return {
                "uri": uri,
                "kind": kind,
                "label": rel,
                "summary": f"工作区文件 `{rel}` ({data.get('size', 0)} bytes)",
                "content": txt[:cap] if txt else f"[二进制/富媒体文件: {data.get('preview_kind')}]",
                "path": rel,
            }
        except Exception:
            return None

    if kind == "paper":
        paper = storage.get_paper_project(ident)
        if not paper:
            return None
        figs = paper.get("figures") or []
        summary = f"目标会场：{paper['venue_id']} | 图件数：{len(figs)} | 双栏：{'是' if paper['two_column'] else '否'}"
        body = f"{summary}\n摘要笔记：{paper.get('abstract_notes', '')[:400]}"
        if full:
            body += f"\nLaTeX 片段：\n{(paper.get('manuscript_tex') or '')[:3500]}"
        return {"uri": uri, "kind": kind, "label": paper["title"], "summary": summary, "content": body}

    if kind == "figure":
        parts = ident.split("/", 1)
        if len(parts) != 2:
            return None
        paper = storage.get_paper_project(parts[0])
        fig = storage.get_paper_figure(parts[1])
        if not paper or not fig:
            return None
        findings = "; ".join(fig.get("key_findings") or [])
        ds = fig.get("data_summary") or {}
        gt = ds.get("ground_truth_numbers") or []
        summary = f"Fig.{fig['order_index']} ({fig['label']}) · {fig.get('caption', '')[:160]}"
        body = (
            f"论文：《{paper['title']}》 | 图件：{fig['file_path']}\n"
            f"图注：{fig.get('caption', '')}\n核心定量结论：{findings}\n"
            + (f"原始 CSV 真相数值：{gt[:20]}" if gt else "")
        )
        return {"uri": uri, "kind": kind, "label": f"Fig.{fig['order_index']} {fig['title']}", "summary": summary, "content": body}

    if kind == "brainstorm":
        sess = bs_mod.get_session(ident)
        if not sess:
            return None
        chosen = next((d for d in (sess.get("directions") or []) if d.get("id") == sess.get("selected_direction_id")), None)
        summary = f"议题：{sess['topic'][:120]} | 阶段：{sess['stage']}"
        body = summary
        if chosen:
            body += f"\n锁定方向：{chosen['title']}\n假说：{chosen['hypothesis']}\n方法：{chosen['method']}"
        if full:
            body += f"\n\n{sess.get('document_md', '')[:3000]}"
        return {"uri": uri, "kind": kind, "label": sess["title"], "summary": summary, "content": body}

    if kind == "thread":
        conv = storage.get_conversation(ident)
        if not conv:
            return None
        msgs = storage.list_messages(ident)[-6:]
        digest = "\n".join(f"- [{m['role']}] {str(m.get('content') or '')[:220]}" for m in msgs)
        return {
            "uri": uri,
            "kind": kind,
            "label": conv["title"],
            "summary": f"历史科研会话（{len(msgs)} 条最近消息）",
            "content": digest or "（该会话尚无消息）",
        }

    if kind == "cli":
        cfg = load_config()
        ag = cli_agents.get_cli_agent(cfg, ident)
        if not ag:
            return None
        return {
            "uri": uri,
            "kind": kind,
            "label": ag.name,
            "summary": f"本机 CLI 智能体 ({ag.kind}) · 默认模型 {ag.default_model or 'auto'}",
            "content": f"CLI Agent `{ag.name}` (id={ag.id}, kind={ag.kind}, permission={ag.permission_mode})",
        }

    if kind == "skill":
        sk = get_skill_detail(ident)
        if not sk:
            return None
        return {
            "uri": uri,
            "kind": kind,
            "label": f"/{sk['slug']}",
            "summary": sk.get("description", ""),
            "content": str(sk.get("body") or "")[: (3200 if full else 1200)],
        }

    if kind == "mission":
        m = storage.get_mission(ident)
        if not m:
            return None
        sp_lines = "\n".join(
            f"- Sprint {s['sprint_number']} ({s['status']}): {s['title']}"
            for s in (m.get("sprints") or [])
        )
        return {
            "uri": uri,
            "kind": kind,
            "label": m["title"],
            "summary": f"科研冲刺 ({m['status']}) · 目标：{m.get('objective', '')[:120]}",
            "content": f"目标：{m.get('objective', '')}\n冲刺阶段：\n{sp_lines}",
        }

    if kind == "plan":
        pl = storage.get_research_plan(ident)
        if not pl:
            return None
        return {
            "uri": uri,
            "kind": kind,
            "label": f"{pl['title']} (v{pl['version']})",
            "summary": f"实验方案 v{pl['version']} · {pl['status']}",
            "content": (pl.get("plan_md") or "")[: (3600 if full else 1400)],
        }

    if kind == "library_paper":
        if "/" in ident:
            proj_part, lp_id = ident.split("/", 1)
            lp = storage.get_project_paper(proj_part, lp_id)
        else:
            lp = storage.get_project_paper_by_id(ident)
        if not lp:
            return None
        authors_str = ", ".join(str(a) for a in (lp.get("authors") or [])[:6]) or "Unknown"
        year_str = str(lp.get("year") or "n.d.")
        pages_n = int(lp.get("fulltext_pages") or 0)
        summary = f"{authors_str} ({year_str}) · {lp.get('journal') or '未注明期刊'} · DOI: {lp.get('doi') or '无'} · 全文 {pages_n} 页"
        lines = [
            f"标题：{lp['title']}",
            f"作者：{authors_str} | 年份：{year_str} | 期刊：{lp.get('journal') or '—'} | DOI：{lp.get('doi') or '—'}",
            f"全文状态：{lp.get('fulltext_status') or 'none'}（已索引 {pages_n} 页）",
        ]
        if lp.get("abstract"):
            lines.append(f"摘要：{str(lp['abstract'])[: (1600 if full else 600)]}")
        chunks = storage.list_paper_chunks(lp["project_id"], lp["id"], source_scope="fulltext")
        if chunks:
            excerpt_cap = 5 if full else 2
            lines.append("原文摘录：")
            for ch in chunks[:excerpt_cap]:
                lines.append(f"- [p.{ch['page_number']}] {str(ch.get('text') or '')[:320]}")
        return {
            "uri": uri,
            "kind": kind,
            "label": lp["title"],
            "summary": summary[:240],
            "content": "\n".join(lines)[: (4000 if full else 1600)],
            "paper_id": lp["id"],
        }

    if kind == "hypothesis":
        if "/" in ident:
            proj_part, hyp_id = ident.split("/", 1)
            hyp = storage.get_research_hypothesis(proj_part, hyp_id)
        else:
            hyp = storage.get_research_hypothesis(ident)
        if not hyp:
            return None
        pc = hyp.get("precedent_check") if isinstance(hyp.get("precedent_check"), dict) else None
        ft = hyp.get("falsification_test") if isinstance(hyp.get("falsification_test"), dict) else {}
        summary = f"状态：{hyp['status']} | 反查新：{hyp.get('novelty_verdict', 'unchecked')} | {str(hyp.get('hypothesis_statement') or '')[:140]}"
        lines = [
            f"假说标题：{hyp['title']}",
            f"状态：{hyp['status']} | 反查新结论：{hyp.get('novelty_verdict', 'unchecked')}",
            f"假说陈述：{hyp.get('hypothesis_statement') or ''}",
        ]
        if hyp.get("gap_summary"):
            lines.append(f"研究空白：{hyp['gap_summary']}")
        if hyp.get("mechanism_rationale"):
            lines.append(f"机理解释：{hyp['mechanism_rationale']}")
        if ft.get("mvp_experiment") or ft.get("falsification_threshold"):
            lines.append(
                f"证伪实验：{ft.get('mvp_experiment') or '—'} | 证伪阈值：{ft.get('falsification_threshold') or '—'}"
            )
        if pc and pc.get("summary"):
            lines.append(f"反查新摘要：{pc['summary']}")
        return {
            "uri": uri,
            "kind": kind,
            "label": hyp["title"],
            "summary": summary[:240],
            "content": "\n".join(lines)[: (3600 if full else 1600)],
            "hypothesis_id": hyp["id"],
        }

    if kind == "crystal":
        cry = crystals_mod.get_crystal(ident)
        if not cry:
            return None
        origin_lbl = "文献摘录" if cry.get("source_kind") == "literature_quote" else "内部结晶"
        status_val = str(cry.get("status") or "candidate")
        status_note = ""
        if status_val == "candidate":
            status_note = " [待核验候选 — 不可作为已证实定论]"
        elif status_val == "superseded":
            status_note = " [已被更新结晶取代]"
        lines = [
            f"来源属性：{origin_lbl} ({cry.get('source_kind', 'research_note')}) | 类型：{cry.get('crystal_type', 'insight')} | 状态：{status_val}{status_note}",
            f"内容：{cry.get('content') or ''}",
        ]
        if cry.get("evidence_quote"):
            lines.append(f"原文溯源：{cry['evidence_quote']}")
        if cry.get("source_label") or cry.get("source_uri"):
            lines.append(f"来源标注：{cry.get('source_label') or '—'} ({cry.get('source_uri') or '无 URI'})")
        if cry.get("citation_key"):
            lines.append(f"BibTeX 引文键：{cry['citation_key']}")
        if cry.get("tags"):
            lines.append(f"标签：{', '.join(str(t) for t in cry['tags'])}")
        summary = f"{origin_lbl} · {cry.get('crystal_type', 'insight')} · {str(cry.get('content') or '')[:140]}"
        return {
            "uri": uri,
            "kind": kind,
            "label": cry["title"],
            "summary": summary[:240],
            "content": "\n".join(lines)[: (4000 if full else 1800)],
            "crystal_id": cry["id"],
            "status": status_val,
            "source_kind": str(cry.get("source_kind") or "research_note"),
            "source_origin_label": origin_lbl,
            "evidence_quote": str(cry.get("evidence_quote") or ""),
            "source_uri": str(cry.get("source_uri") or ""),
            "source_label": str(cry.get("source_label") or ""),
            "citation_key": str(cry.get("citation_key") or ""),
        }

    return None


def extract_and_render_references(text: str, max_chars: int = 3600) -> str:
    """Parse @[label](probelab://kind/id) mentions and render an Alma-style <referenced_objects> block."""
    matches = REF_TOKEN_RE.findall(text or "")
    if not matches:
        return ""
    blocks: list[str] = ["<referenced_objects>"]
    seen: set[str] = set()
    used = 30
    for label, kind, ident in matches[:10]:
        uri = f"probelab://{kind}/{ident}"
        if uri in seen:
            continue
        seen.add(uri)
        resolved = resolve_reference(uri, full=False)
        if not resolved:
            blk = f"- [{label}]({uri}) (MISSING: 对象不存在或已删除)"
        else:
            body = str(resolved.get("content") or resolved.get("summary") or "").strip()
            blk = f"### [{resolved['label']}]({uri}) [{kind}]\n{body[:900]}"
        if used + len(blk) + 20 > max_chars:
            break
        blocks.append(blk)
        used += len(blk) + 2
    blocks.append("</referenced_objects>")
    return "\n\n".join(blocks) if len(blocks) > 2 else ""


def get_dispatch_snapshot() -> dict[str, Any]:
    """Alma Herdr-style multi-agent dispatch monitor grouped by attention priority:
    1. needs_input (pending user approvals)
    2. working (currently running native & external CLI threads)
    3. recent_done (recently completed / paused threads)
    """
    convs = storage.list_conversations()
    convs_by_id = {c["id"]: c for c in convs}
    projects_by_id = {p["id"]: p["name"] for p in storage.list_projects()}
    active_runs = {r.conversation_id: r for r in event_bus.list_runs()}
    now = time.time()

    needs_input: list[dict[str, Any]] = []
    working: list[dict[str, Any]] = []
    recent_done: list[dict[str, Any]] = []

    for c in convs:
        cid = c["id"]
        meta = c.get("metadata") or {}
        run = active_runs.get(cid)
        proj_name = projects_by_id.get(c.get("project_id") or "default", "ProbeLab")
        if run:
            approvals = event_bus.pending_approvals(cid)
            last_part_preview = ""
            for p in reversed(run.parts):
                if p.get("type") in {"text", "reasoning", "cli_run", "tool"}:
                    last_part_preview = str(p.get("text") or p.get("output") or p.get("name") or "")[:120]
                    if last_part_preview:
                        break
            item = {
                "conversation_id": cid,
                "title": c["title"],
                "project_id": c.get("project_id") or "default",
                "project_name": proj_name,
                "runtime_kind": run.runtime_kind or ("cli" if meta.get("runtime_kind") == "cli" else "native"),
                "agent_label": run.agent_label or c.get("model") or "ProbeLab Agent",
                "model": run.model or c.get("model") or "",
                "elapsed_s": max(0, int(now - run.started_at)),
                "status": "needs_input" if approvals else "working",
                "approvals": approvals,
                "preview": last_part_preview,
                "steer_count": len(run.steer_notes),
                "updated_at": c["updated_at"],
            }
            if approvals:
                needs_input.append(item)
            else:
                working.append(item)
        else:
            if meta.get("thread_status") == "archived":
                continue
            recent_done.append(
                {
                    "conversation_id": cid,
                    "title": c["title"],
                    "project_id": c.get("project_id") or "default",
                    "project_name": proj_name,
                    "runtime_kind": str(meta.get("runtime_kind") or "native"),
                    "agent_label": str(meta.get("cli_agent_id") or c.get("model") or "ProbeLab Agent"),
                    "model": c.get("model") or "",
                    "status": str(meta.get("thread_status") or c.get("status") or "idle"),
                    "pinned": bool(meta.get("pinned")),
                    "favorite": bool(meta.get("favorite")),
                    "updated_at": c["updated_at"],
                }
            )

    ready_cli = [
        {
            "id": a["id"],
            "name": a["name"],
            "kind": a["kind"],
            "detected": bool(a.get("detected")),
            "version": a.get("version") or "",
            "default_model": a.get("default_model") or "",
        }
        for a in cli_agents.list_detected_agents(force_refresh=False)
        if a.get("detected") and a.get("enabled", True)
    ]

    return {
        "counts": {
            "needs_input": len(needs_input),
            "working": len(working),
            "recent_done": len(recent_done),
            "ready_cli": len(ready_cli),
        },
        "needs_input": needs_input,
        "working": working,
        "recent_done": recent_done[:24],
        "ready_cli_agents": ready_cli,
        "ts": now,
    }


def compute_context_usage(conversation_id: str) -> dict[str, Any]:
    """Compute real-time context window utilization for the Alma-style Context Ring."""
    conv = storage.get_conversation(conversation_id)
    if not conv:
        raise LookupError("找不到该会话。")
    cfg = load_config()
    window = max(4096, int(cfg.chat.context_window or 128000))
    msgs = storage.list_messages(conversation_id)
    pid = project_hub.resolve_project_id(conv.get("project_id") or "default")
    isolated = bool((conv.get("metadata") or {}).get("isolated"))
    pipe_rec = storage.get_project_pipeline_record(pid)
    auto_inject = False if isolated else bool(pipe_rec.get("auto_inject_knowledge", True))
    kb_ctx = "" if (isolated or not auto_inject) else project_hub.build_knowledge_context(pid, target="chat", max_chars=2200)
    kb_tokens = _estimate_tokens(kb_ctx)
    sys_tokens = 850 + kb_tokens

    msg_tokens = 0
    tool_tokens = 0
    for m in msgs:
        msg_tokens += _estimate_tokens(str(m.get("content") or ""))
        for p in m.get("parts") or []:
            if p.get("type") in {"tool", "cli_run"}:
                tool_tokens += _estimate_tokens(str(p.get("output") or "")[:2000])

    total_tokens = sys_tokens + msg_tokens + tool_tokens
    ratio = min(1.0, round(total_tokens / float(window), 4))
    active_cards = 0 if (isolated or not auto_inject) else len(project_hub.list_active_verified_cards(pid))
    active_crystals = 0 if (isolated or not auto_inject) else len(crystals_mod.recall_crystals(pid, limit=50))
    return {
        "conversation_id": conversation_id,
        "used_tokens": total_tokens,
        "context_window": window,
        "ratio": ratio,
        "percent": int(round(ratio * 100)),
        "message_count": len(msgs),
        "system_and_memory_tokens": sys_tokens,
        "conversation_tokens": msg_tokens,
        "tool_tokens": tool_tokens,
        "auto_inject_knowledge": auto_inject,
        "active_knowledge_cards": active_cards,
        "active_crystals": active_crystals,
        "estimation_method": "heuristic_chars_with_crystals",
        "isolated": isolated,
        "suggest_compact": ratio >= 0.72,
    }


async def run_side_chat(
    *,
    conversation_id: str,
    question: str,
    history: list[dict[str, str]] | None = None,
    model_profile_id: str = "",
) -> dict[str, Any]:
    """Alma Side Chat (Ctrl+Alt+S): ask quick contextual questions beside the active thread without polluting it."""
    conv = storage.get_conversation(conversation_id)
    if not conv:
        raise LookupError("找不到该会话。")
    q = (question or "").strip()
    if not q:
        raise ValueError("请输入旁白追问内容。")

    msgs = storage.list_messages(conversation_id)[-8:]
    thread_digest = "\n".join(
        f"- [{'用户' if m['role'] == 'user' else '助手'}] {str(m.get('content') or '')[:380]}"
        for m in msgs
    )
    pid = project_hub.resolve_project_id(conv.get("project_id") or "default")
    isolated = bool((conv.get("metadata") or {}).get("isolated"))
    kb_ctx = "" if isolated else project_hub.build_knowledge_context(pid, target="chat", max_chars=1200)
    ref_ctx = extract_and_render_references(q, max_chars=1800)

    cfg = load_config()
    pair = resolve_model_profile(cfg, model_profile_id) if model_profile_id and model_profile_id != "primary" else None
    chat_cfg = pair[0] if pair else resolve_tool_model(cfg, "side_chat")

    if not chat_cfg.api_key.strip() and not is_local_url(chat_cfg.base_url):
        # Deterministic offline fallback (honoring zero-key mode)
        hint_lines = [
            f"当前处于**离线免密钥旁白模式**（会话：《{conv['title']}》）。",
            f"已关联当前线程最近 **{len(msgs)}** 条消息与项目知识代谢记忆。",
            "如需实时推理回答复杂公式/代码追问，请在「设置 → 对话模型」配置云端 API 或本机 Ollama。",
        ]
        if ref_ctx:
            hint_lines.append("\n已解析你的 `@` 引用对象：\n" + ref_ctx[:900])
        return {"answer": "\n\n".join(hint_lines), "model": "offline-sidechat", "used_model": False}

    sys_prompt = (
        "你是 ProbeLab 科研旁白助手（Side Chat）。你的回答不会写入主实验对话流，"
        "请用精炼、严谨、直击要点的中文回答用户的即时追问（公式推导、概念辨析、代码检查或审稿核对）。\n\n"
        f"【当前主会话标题】{conv['title']}\n"
        f"【主会话最近摘录】\n{thread_digest or '（尚无历史消息）'}\n"
        + (f"\n{kb_ctx}\n" if kb_ctx else "")
        + (f"\n{ref_ctx}\n" if ref_ctx else "")
    )
    chat_history: list[dict[str, Any]] = [{"role": "system", "content": sys_prompt}]
    for h in (history or [])[-6:]:
        role = h.get("role")
        if role in {"user", "assistant"} and str(h.get("content") or "").strip():
            chat_history.append({"role": role, "content": str(h["content"])[:1500]})
    chat_history.append({"role": "user", "content": q})

    try:
        resp = await complete_chat(cfg=chat_cfg, messages=chat_history, tools=None, stream=False, max_tokens=1600)
        return {
            "answer": (resp.text or "").strip() or "（模型未返回内容）",
            "model": chat_cfg.model,
            "used_model": True,
            "privacy_report": resp.privacy_report,
        }
    except PrivacyBlockedError:
        raise
    except Exception as exc:
        return {
            "answer": f"旁白模型暂时不可用（{exc}）。你仍可继续在主对话中工作或切换本地模型。",
            "model": chat_cfg.model,
            "used_model": False,
        }


def get_workspace_changes(conversation_id: str) -> dict[str, Any]:
    """Alma Artifact Sidebar 'Changes' tab: git diff when inside a git repo, or recent modified files otherwise."""
    conv = storage.get_conversation(conversation_id)
    if not conv:
        raise LookupError("找不到该会话。")
    cwd = Path(conv["cwd"]).resolve()
    if not cwd.is_dir():
        return {"mode": "workspace_files", "branch": "", "files": [], "diff": ""}

    # Check if cwd belongs to its own git repository (never leak parent ProbeLab repo into sandboxed workspaces!)
    from ..config import APP_ROOT

    is_git = False
    try:
        top = subprocess.run(
            ["git", "rev-parse", "--show-toplevel"],
            cwd=str(cwd),
            capture_output=True,
            text=True,
            timeout=4,
        )
        if top.returncode == 0 and top.stdout.strip():
            top_path = Path(top.stdout.strip()).resolve()
            # Only treat as a git repo if it's NOT the host ProbeLab repo leaking into a sandbox subdir
            is_git = (top_path == cwd) or (top_path != APP_ROOT.resolve())
    except Exception:
        is_git = False

    if is_git:
        try:
            br = subprocess.run(
                ["git", "rev-parse", "--abbrev-ref", "HEAD"],
                cwd=str(cwd),
                capture_output=True,
                text=True,
                timeout=4,
            )
            branch = br.stdout.strip() if br.returncode == 0 else ""
            st = subprocess.run(
                ["git", "status", "--porcelain", "--", "."],
                cwd=str(cwd),
                capture_output=True,
                text=True,
                timeout=6,
            )
            files: list[dict[str, Any]] = []
            for ln in (st.stdout or "").splitlines():
                if len(ln) >= 4:
                    code = ln[:2].strip() or "M"
                    rel = ln[3:].strip().strip('"')
                    files.append({"path": rel, "status": code, "size": 0, "mtime": 0})
            df = subprocess.run(
                ["git", "diff", "--no-color", "--", "."],
                cwd=str(cwd),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=8,
            )
            diff_text = (df.stdout or "")[:48000]
            return {"mode": "git", "branch": branch, "files": files[:100], "diff": diff_text}
        except Exception:
            pass

    # Non-git scientific sandbox: list recently created/modified workspace files sorted by mtime
    recent: list[dict[str, Any]] = []
    for p in cwd.rglob("*"):
        if not p.is_file():
            continue
        try:
            rel = p.relative_to(cwd).as_posix()
            if rel.startswith(".") or "/." in rel:
                continue
            stat = p.stat()
            recent.append({"path": rel, "status": "A", "size": stat.st_size, "mtime": stat.st_mtime})
        except Exception:
            continue
    recent.sort(key=lambda x: x["mtime"], reverse=True)
    return {
        "mode": "workspace_files",
        "branch": "",
        "files": recent[:60],
        "diff": "",
    }
