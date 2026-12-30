"""ProbeLab Scientific Brainstorm Studio: direction cards & living brainstorm.md
with literature grounding, peer-review critique, and hypothesis evolution."""
from __future__ import annotations

import json
import re
import time
import uuid
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, Field

from .. import storage
from ..config import WORKSPACES_DIR, load_config
from . import council, literature
from .llm_client import complete_chat
from .privacy import PrivacyBlockedError, is_local_url
from .tools import ToolExecutor

MODEL_REQUIRED_MSG = "头脑风暴需要配置可用真实模型，请在「设置 → 模型配置」中填写 API Key 或本地模型地址后重试。"

BrainstormLens = Literal["multi_angle", "cross_domain", "first_principles", "contrarian", "bottleneck"]

LENS_LABELS: dict[str, tuple[str, str]] = {
    "multi_angle": ("多维发散", "从机理创新、方法重构、评测基准与跨界应用四个互补视角切入"),
    "cross_domain": ("跨学科迁移", "借用其他成熟学科的核心数学/物理/生物框架迁移求解当前难题"),
    "first_principles": ("第一性原理", "剥离既有套路，回到问题底层约束与物理/信息论极限重新推导"),
    "contrarian": ("反向质疑", "挑战领域默认共识与主流基线假设，寻找被忽略的反例与新范式"),
    "bottleneck": ("瓶颈突破", "聚焦算力、数据稀缺、泛化误差或可复现性等核心瓶颈设计破局方案"),
}


class CreateBrainstormReq(BaseModel):
    project_id: str = "default"
    topic: str = Field(..., min_length=2, max_length=2000)
    discipline: str = Field(default="通用交叉学科", max_length=80)
    lens: BrainstormLens = "multi_angle"
    ground_literature: bool = True


class SelectDirectionReq(BaseModel):
    direction_id: str = Field(..., min_length=1, max_length=80)


class CritiqueReq(BaseModel):
    direction_ids: list[str] = Field(default_factory=list, max_length=12)
    ground_literature: bool = True


class EvolveReq(BaseModel):
    direction_ids: list[str] = Field(..., min_length=2, max_length=6)
    focus: str = Field(default="", max_length=600)


class DiscussReq(BaseModel):
    message: str = Field(..., min_length=1, max_length=2000)
    section: str = Field(default="", max_length=120)


class UpdateDocumentReq(BaseModel):
    document_md: str | None = None
    resync: bool = False


def _now() -> float:
    return time.time()


def _row_to_session(row: Any) -> dict[str, Any]:
    d = dict(row)
    return {
        "id": d["id"],
        "project_id": d["project_id"] or "default",
        "title": d["title"],
        "topic": d["topic"],
        "discipline": d["discipline"],
        "lens": d["lens"],
        "stage": d["stage"],
        "selected_direction_id": d["selected_direction_id"] or "",
        "directions": json.loads(d.get("directions_json") or "[]"),
        "literature": json.loads(d.get("literature_json") or "[]"),
        "messages": json.loads(d.get("messages_json") or "[]"),
        "document_md": d.get("document_md") or "",
        "created_at": d["created_at"],
        "updated_at": d["updated_at"],
    }


def list_sessions(project_id: str | None = None) -> list[dict[str, Any]]:
    with storage.get_conn() as conn:
        if project_id and project_id != "all":
            rows = conn.execute(
                "SELECT * FROM brainstorm_sessions WHERE project_id = ? ORDER BY updated_at DESC LIMIT 80",
                (project_id,),
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM brainstorm_sessions ORDER BY updated_at DESC LIMIT 80").fetchall()
        return [_row_to_session(r) for r in rows]


def get_session(session_id: str) -> dict[str, Any] | None:
    with storage.get_conn() as conn:
        row = conn.execute("SELECT * FROM brainstorm_sessions WHERE id = ?", (session_id,)).fetchone()
        return _row_to_session(row) if row else None


def delete_session(session_id: str) -> bool:
    with storage.get_conn() as conn:
        cur = conn.execute("DELETE FROM brainstorm_sessions WHERE id = ?", (session_id,))
        return cur.rowcount > 0


def _save_session(sess: dict[str, Any]) -> dict[str, Any]:
    sess["updated_at"] = _now()
    with storage.get_conn() as conn:
        conn.execute(
            """
            INSERT INTO brainstorm_sessions (
                id, project_id, title, topic, discipline, lens, stage,
                selected_direction_id, directions_json, literature_json,
                messages_json, document_md, created_at, updated_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            ON CONFLICT(id) DO UPDATE SET
                title=excluded.title,
                topic=excluded.topic,
                discipline=excluded.discipline,
                lens=excluded.lens,
                stage=excluded.stage,
                selected_direction_id=excluded.selected_direction_id,
                directions_json=excluded.directions_json,
                literature_json=excluded.literature_json,
                messages_json=excluded.messages_json,
                document_md=excluded.document_md,
                updated_at=excluded.updated_at
            """,
            (
                sess["id"],
                sess["project_id"],
                sess["title"][:120],
                sess["topic"],
                sess["discipline"],
                sess["lens"],
                sess["stage"],
                sess["selected_direction_id"],
                json.dumps(sess["directions"], ensure_ascii=False),
                json.dumps(sess["literature"], ensure_ascii=False),
                json.dumps(sess["messages"], ensure_ascii=False),
                sess["document_md"],
                sess["created_at"],
                sess["updated_at"],
            ),
        )
    return sess


def render_brainstorm_document(sess: dict[str, Any]) -> str:
    """Build the living structured brainstorm.md document synced beside the ideation canvas."""
    lens_name, lens_desc = LENS_LABELS.get(sess.get("lens", "multi_angle"), LENS_LABELS["multi_angle"])
    dirs: list[dict[str, Any]] = sess.get("directions") or []
    lit: list[dict[str, Any]] = sess.get("literature") or []
    msgs: list[dict[str, Any]] = sess.get("messages") or []
    selected_id = sess.get("selected_direction_id") or ""
    selected = next((d for d in dirs if d.get("id") == selected_id), None)

    lines: list[str] = [
        f"# 科研头脑风暴 · {sess['title']}",
        "",
        "## 1. 研究议题与核心痛点",
        f"- **原始议题**：{sess['topic']}",
        f"- **所属学科**：{sess['discipline']}",
        f"- **发散视角**：{lens_name}（{lens_desc}）",
        "",
        "## 2. 文献锚定与研究缺口",
    ]
    if lit:
        for p in lit[:6]:
            year = p.get("year") or "年份待核"
            venue = p.get("venue") or ", ".join(p.get("sources") or [])
            ref_link = p.get("doi") or p.get("url") or ""
            lines.append(f"- **[{p.get('number', '-')}] {p.get('title', '未命名文献')}**（{year} · {venue}）{f' `{ref_link}`' if ref_link else ''}")
    else:
        lines.append("- 尚未挂载公开文献锚点，建议点击「文献查新与审稿对抗」联网核对 OpenAlex / arXiv 查重。")

    lines.extend(["", "## 3. 候选科研方向对比"])
    if dirs:
        lines.append("| 方向 | 新/可/影 | Elo |")
        lines.append("| --- | :---: | :---: |")
        for d in dirs:
            mark = " ★" if d.get("id") == selected_id else ""
            raw_title = str(d.get("title") or "")
            short_title = raw_title if len(raw_title) <= 11 else raw_title[:10].rstrip("：:，,、 ") + "…"
            lines.append(
                f"| **{d.get('letter', '')}.{mark}** {short_title} | "
                f"{d.get('novelty', 7)}/{d.get('feasibility', 7)}/{d.get('impact', 7)} | **{d.get('elo', 1200)}** |"
            )
        lines.append("")
        for d in dirs:
            lines.append(f"### 方向 {d.get('letter', '')}：{d.get('title', '')}")
            lines.append(f"- **核心假说**：{d.get('hypothesis', '')}")
            lines.append(f"- **验证路径**：{d.get('method', '')}")
            if d.get("literature_gap"):
                lines.append(f"- **文献缺口**：{d.get('literature_gap')}")
            lines.append("")
    else:
        lines.append("- 暂无候选方向。")

    lines.extend(["", "## 4. 选定主攻假说与验证路径"])
    if selected:
        lines.append(f"- **已锁定主攻方向**：方向 {selected.get('letter', '')} · **{selected.get('title', '')}**")
        lines.append(f"- **可证伪假说**：{selected.get('hypothesis', '')}")
        lines.append(f"- **核心方法与对照设计**：{selected.get('method', '')}")
        lines.append(f"- **首个可核验里程碑**：{selected.get('next_step', '构建最小可复现基线并记录原始指标表。')}")
    else:
        lines.append("- 尚未锁定主攻方向。可在左侧方向卡片点击「选定此方向 ↗」，或勾选 2 个以上方向进行「交叉演化融合」。")

    lines.extend(["", "## 5. 虚拟审稿风险与讨论纪要"])
    if dirs:
        for d in dirs:
            if d.get("critique"):
                lines.append(f"- **方向 {d.get('letter', '')} 风险预警**：{d['critique']}")
    user_notes = [m for m in msgs if m.get("role") == "assistant" and m.get("section")]
    if user_notes:
        lines.append("")
        lines.append("### 分节讨论与多模型圆桌纪要")
        for note in user_notes[-6:]:
            summary = " ".join(str(note.get("content") or "").split())[:260]
            lines.append(f"- **{note['section']}**：{summary}")

    return "\n".join(lines).strip() + "\n"


def _extract_json_block(text: str) -> Any:
    cleaned = (text or "").strip()
    m = re.search(r"```(?:json)?\s*([\s\S]+?)```", cleaned)
    if m:
        cleaned = m.group(1).strip()
    try:
        return json.loads(cleaned)
    except Exception:
        start = min((i for i in (cleaned.find("["), cleaned.find("{")) if i >= 0), default=-1)
        if start >= 0:
            end = max(cleaned.rfind("]"), cleaned.rfind("}"))
            if end > start:
                return json.loads(cleaned[start : end + 1])
        raise


def _clamp_score(val: Any, default: int = 7) -> int:
    try:
        return max(1, min(10, int(round(float(val)))))
    except Exception:
        return default


def _extract_query_terms(topic: str) -> str:
    ascii_tokens = re.findall(r"[A-Za-z0-9][A-Za-z0-9\-+/]{1,}", topic)
    if len(ascii_tokens) >= 2:
        return " ".join(ascii_tokens[:10])[:240]
    return " ".join(topic.split())[:180]


def _can_call_model(cfg: Any) -> bool:
    return bool(str(getattr(cfg, "api_key", "") or "").strip()) or is_local_url(str(getattr(cfg, "base_url", "") or ""))


async def _fetch_grounding_papers(topic: str, limit: int = 6) -> tuple[list[dict[str, Any]], str, str]:
    query = _extract_query_terms(topic)
    if not query:
        return [], "empty", "未提取到有效检索关键词，未能执行文献查新。"
    try:
        executor = ToolExecutor(WORKSPACES_DIR / "default")
        res = await literature.search(
            executor,
            {"query": query, "sources": ["OpenAlex", "arXiv"], "limit": limit},
        )
        papers_raw = res.get("papers") or []
        errors = res.get("errors") or {}
        counts = res.get("counts") or {}
        papers = [
            {
                "number": p.get("number", i + 1),
                "title": p.get("title", ""),
                "year": p.get("year"),
                "venue": p.get("venue", ""),
                "authors": (p.get("authors") or [])[:4],
                "doi": p.get("doi", ""),
                "url": p.get("url", ""),
                "sources": p.get("sources") or [],
                "abstract": (p.get("abstract") or "")[:360],
            }
            for i, p in enumerate(papers_raw[:limit])
        ]
        err_summary = "；".join(f"{src}: {msg}" for src, msg in errors.items())
        if not counts and errors:
            return [], "error", f"文献查新失败（{err_summary}），当前结论未经过外部文献核验。"
        if errors and papers:
            return papers, "partial", f"部分文献来源检索失败（{err_summary}），已保留其余来源结果。"
        if not papers:
            return [], "empty", f"公开文献库未匹配到「{query[:40]}」相关题录，请尝试换用英文关键词。"
        return papers, "ok", ""
    except Exception as exc:
        return [], "error", f"文献查新异常（{type(exc).__name__}: {str(exc)[:160]}），当前结论未经过外部文献核验。"


async def _llm_generate_directions(
    topic: str, discipline: str, lens: str, papers: list[dict[str, Any]], project_id: str = "default"
) -> tuple[list[dict[str, Any]] | None, str]:
    from . import project_hub

    cfg = load_config().chat
    if not _can_call_model(cfg):
        return None, MODEL_REQUIRED_MSG
    lens_name, lens_desc = LENS_LABELS.get(lens, LENS_LABELS["multi_angle"])
    lit_context = "\n".join(
        f"[{p['number']}] {p['title']} ({p.get('year') or ''}, {p.get('venue') or ''}) {p.get('abstract', '')[:220]}"
        for p in papers[:6]
    ) or "（无外部检索题录，请基于学科常识分析，并明确标注需后续查新验证。）"
    kb_ctx = project_hub.build_knowledge_context(project_id, target="brainstorm", max_chars=1600)

    prompt = (
        "你是 ProbeLab 科研头脑风暴主理人（融合方向卡片架构与假说生成及审稿机制）。\n"
        f"请围绕研究议题生成 4 个**彼此显著区分、具体可执行、可证伪**的科研方向。\n\n"
        f"研究议题：{topic}\n"
        f"学科领域：{discipline}\n"
        f"发散视角：{lens_name}（{lens_desc}）\n"
        + (f"{kb_ctx}\n\n" if kb_ctx else "")
        + f"已检索公开文献参考（严禁编造未出现的文献编号）：\n{lit_context}\n\n"
        "请严格返回 JSON 数组（不要任何额外解释文本），数组包含 4 个对象，每个对象包含字段：\n"
        '{"title":"精炼中文标题(<=26字)","angle":"切入视角标签(<=10字)","hypothesis":"可证伪的核心科学假说(60-120字)",'
        '"method":"具体实验/计算验证方案与对照指标(60-120字)","literature_gap":"与现有工作的关键差异与研究缺口(40-90字)",'
        '"critique":"虚拟审稿人最尖锐的质疑或潜在失效点(40-90字)","next_step":"48小时内可落地的最小验证里程碑(30-70字)",'
        '"novelty":8,"feasibility":8,"impact":8}'
    )
    try:
        resp = await complete_chat(
            cfg,
            [{"role": "user", "content": prompt}],
            tools=None,
            max_tokens=2800,
            stream=False,
        )
    except PrivacyBlockedError as exc:
        return None, str(exc)
    except Exception as exc:
        return None, f"模型调用失败（{str(exc)[:200]}），请在「设置 → 模型配置」中检查接口与密钥后重试。"
    try:
        raw_list = _extract_json_block(resp.text)
    except Exception:
        return None, "模型返回的方向内容不是有效 JSON，未写入任何伪方向，请重试或切换模型。"
    if not isinstance(raw_list, list) or not raw_list:
        return None, "模型未返回有效的候选方向数组，未写入任何伪方向，请重试或切换模型。"
    out: list[dict[str, Any]] = []
    for idx, item in enumerate(raw_list[:4]):
        if not isinstance(item, dict) or not str(item.get("title") or "").strip():
            continue
        nov = _clamp_score(item.get("novelty"), 7)
        feas = _clamp_score(item.get("feasibility"), 7)
        imp = _clamp_score(item.get("impact"), 7)
        elo = 1150 + nov * 3 + feas * 3 + imp * 3
        out.append(
            {
                "id": f"dir_{uuid.uuid4().hex[:8]}",
                "letter": chr(ord("A") + len(out)),
                "title": str(item["title"]).strip()[:60],
                "angle": str(item.get("angle") or lens_name)[:24],
                "hypothesis": str(item.get("hypothesis") or "").strip(),
                "method": str(item.get("method") or "").strip(),
                "literature_gap": str(item.get("literature_gap") or "").strip(),
                "critique": str(item.get("critique") or "").strip(),
                "next_step": str(item.get("next_step") or "").strip(),
                "novelty": nov,
                "feasibility": feas,
                "impact": imp,
                "elo": elo,
                "evolved_from": [],
            }
        )
    if not out:
        return None, "模型返回的方向缺少有效标题或结构，未写入任何伪方向，请重试。"
    return out, ""


async def create_session(req: CreateBrainstormReq) -> tuple[dict[str, Any], bool]:
    topic = req.topic.strip()
    if not topic:
        raise ValueError("请输入头脑风暴的研究议题或灵感。")
    if not storage.get_project(req.project_id):
        raise ValueError("找不到指定的科研项目。")

    if req.ground_literature:
        papers, g_status, g_warning = await _fetch_grounding_papers(topic, limit=6)
    else:
        papers, g_status, g_warning = [], "disabled", ""
    llm_dirs, llm_err = await _llm_generate_directions(topic, req.discipline, req.lens, papers, project_id=req.project_id)

    title = (topic[:34] + "…") if len(topic) > 36 else topic
    now = _now()
    if not llm_dirs:
        err_sess: dict[str, Any] = {
            "id": "",
            "project_id": req.project_id,
            "title": title,
            "topic": topic,
            "discipline": req.discipline.strip() or "通用交叉学科",
            "lens": req.lens,
            "stage": "requires_model",
            "selected_direction_id": "",
            "directions": [],
            "literature": papers,
            "messages": [
                {"id": uuid.uuid4().hex[:8], "role": "user", "content": topic, "ts": now},
            ],
            "document_md": "",
            "requires_model": True,
            "model_error": llm_err or MODEL_REQUIRED_MSG,
            "grounding_status": g_status,
            "grounding_warning": g_warning,
            "created_at": now,
            "updated_at": now,
        }
        return err_sess, False

    intro_msg = (
        f"已围绕「{title}」生成 {len(llm_dirs)} 个互补科研方向"
        + (f"，并挂载了 {len(papers)} 篇公开文献作为查新锚点。" if papers else "。")
        + (f"（查新提示：{g_warning}）" if g_warning else "")
        + "你可以点击任意卡片上的「选定此方向 ↗」锁定主攻路线，或勾选 2 个以上方向进行「交叉融合演化」。"
    )
    sess: dict[str, Any] = {
        "id": uuid.uuid4().hex[:16],
        "project_id": req.project_id,
        "title": title,
        "topic": topic,
        "discipline": req.discipline.strip() or "通用交叉学科",
        "lens": req.lens,
        "stage": "diverge",
        "selected_direction_id": "",
        "directions": llm_dirs,
        "literature": papers,
        "messages": [
            {"id": uuid.uuid4().hex[:8], "role": "user", "content": topic, "ts": now},
            {"id": uuid.uuid4().hex[:8], "role": "assistant", "content": intro_msg, "ts": now},
        ],
        "document_md": "",
        "created_at": now,
        "updated_at": now,
    }
    sess["document_md"] = render_brainstorm_document(sess)
    saved = _save_session(sess)
    return {
        **saved,
        "requires_model": False,
        "model_error": "",
        "grounding_status": g_status,
        "grounding_warning": g_warning,
    }, True


def select_direction(session_id: str, direction_id: str) -> dict[str, Any]:
    sess = get_session(session_id)
    if not sess:
        raise LookupError("找不到该头脑风暴会话。")
    chosen = next((d for d in sess["directions"] if d.get("id") == direction_id), None)
    if not chosen:
        raise ValueError("找不到对应的科研方向。")
    sess["selected_direction_id"] = direction_id
    sess["stage"] = "commit"
    now = _now()
    sess["messages"].append(
        {
            "id": uuid.uuid4().hex[:8],
            "role": "user",
            "content": f"选定方向 {chosen['letter']}：{chosen['title']}",
            "ts": now,
        }
    )
    sess["messages"].append(
        {
            "id": uuid.uuid4().hex[:8],
            "role": "assistant",
            "content": (
                f"已锁定主攻方向 **{chosen['letter']} · {chosen['title']}** 并自动同步至右侧 `brainstorm.md`。\n"
                f"建议首个验证里程碑：{chosen.get('next_step') or '启动文献核验与基线对照实验。'}\n"
                "现在可以直接点击下方流转按钮，将该假说一键送入「专注科研」、「自主探索树」、「论文工坊」或「科研绘图」。"
            ),
            "ts": now,
        }
    )
    sess["document_md"] = render_brainstorm_document(sess)
    saved = _save_session(sess)
    try:
        from . import project_hub

        project_hub.metabolize_brainstorm_session(saved)
    except Exception:
        pass
    return saved


async def critique_session(session_id: str, req: CritiqueReq) -> tuple[dict[str, Any], bool]:
    sess = get_session(session_id)
    if not sess:
        raise LookupError("找不到该头脑风暴会话。")
    dirs: list[dict[str, Any]] = sess["directions"]
    if not dirs:
        raise ValueError("当前没有可供审稿对抗的科研方向。")

    target_ids = set(req.direction_ids) if req.direction_ids else {d["id"] for d in dirs}
    if req.ground_literature:
        fresh, g_status, g_warning = await _fetch_grounding_papers(sess["topic"], limit=6)
    else:
        fresh, g_status, g_warning = [], "disabled", ""

    cfg = load_config().chat
    if not _can_call_model(cfg):
        return (
            {
                **sess,
                "literature": fresh if fresh else sess["literature"],
                "requires_model": True,
                "model_error": MODEL_REQUIRED_MSG,
                "grounding_status": g_status,
                "grounding_warning": g_warning,
            },
            False,
        )

    brief = [
        {
            "id": d["id"],
            "letter": d["letter"],
            "title": d["title"],
            "hypothesis": d["hypothesis"],
            "method": d["method"],
        }
        for d in dirs
        if d["id"] in target_ids
    ]
    kb_block = ""
    try:
        from . import project_hub

        kb_block = project_hub.build_knowledge_context(sess.get("project_id") or "default", target="brainstorm", max_chars=1200)
    except Exception:
        kb_block = ""
    lit_context = "\n".join(
        f"[{p['number']}] {p['title']} ({p.get('year') or ''}, {p.get('venue') or ''})"
        for p in (fresh or sess["literature"])[:6]
    ) or "（无外部检索题录）"
    prompt = (
        "你是顶会/顶刊虚拟审稿人（参考 Reflection & Tournament Elo 评审机制）。\n"
        f"研究议题：{sess['topic']}\n"
        + (f"{kb_block}\n\n" if kb_block else "")
        + f"已检索文献参考：\n{lit_context}\n\n"
        + f"待评审方向列表：{json.dumps(brief, ensure_ascii=False)}\n\n"
        "请严格输出 JSON 数组，为每个方向给出独立客观评分与最尖锐的审稿质疑，并给出相对 Elo 分数（1150-1350 之间，拉开强弱梯度）：\n"
        '[{"id":"dir_xxx","novelty":8,"feasibility":7,"impact":9,"elo":1265,"critique":"尖锐但具建设性的审稿质疑与改进建议(50-110字)"}]'
    )
    try:
        resp = await complete_chat(cfg, [{"role": "user", "content": prompt}], tools=None, max_tokens=2000, stream=False)
    except PrivacyBlockedError as exc:
        return (
            {
                **sess,
                "literature": fresh if fresh else sess["literature"],
                "requires_model": True,
                "model_error": str(exc),
                "grounding_status": g_status,
                "grounding_warning": g_warning,
            },
            False,
        )
    except Exception as exc:
        return (
            {
                **sess,
                "literature": fresh if fresh else sess["literature"],
                "requires_model": True,
                "model_error": f"审稿对抗模型调用失败（{str(exc)[:200]}），未修改任何方向评分。",
                "grounding_status": g_status,
                "grounding_warning": g_warning,
            },
            False,
        )
    try:
        parsed = _extract_json_block(resp.text)
    except Exception:
        return (
            {
                **sess,
                "literature": fresh if fresh else sess["literature"],
                "requires_model": True,
                "model_error": "模型返回的评审结果不是有效 JSON，未修改任何方向评分。",
                "grounding_status": g_status,
                "grounding_warning": g_warning,
            },
            False,
        )
    if not isinstance(parsed, list):
        return (
            {
                **sess,
                "literature": fresh if fresh else sess["literature"],
                "requires_model": True,
                "model_error": "模型返回的评审结果不是有效 JSON 数组，未修改任何方向评分。",
                "grounding_status": g_status,
                "grounding_warning": g_warning,
            },
            False,
        )
    by_id = {str(x.get("id")): x for x in parsed if isinstance(x, dict) and x.get("id")}
    updated_any = False
    for d in dirs:
        rev = by_id.get(d["id"])
        if rev:
            d["novelty"] = _clamp_score(rev.get("novelty"), d.get("novelty", 7))
            d["feasibility"] = _clamp_score(rev.get("feasibility"), d.get("feasibility", 7))
            d["impact"] = _clamp_score(rev.get("impact"), d.get("impact", 7))
            if rev.get("elo") is not None:
                try:
                    d["elo"] = max(1000, min(1500, int(round(float(rev["elo"])))))
                except Exception:
                    pass
            if rev.get("critique"):
                d["critique"] = str(rev["critique"]).strip()
            updated_any = True
    if not updated_any:
        return (
            {
                **sess,
                "literature": fresh if fresh else sess["literature"],
                "requires_model": True,
                "model_error": "模型评审结果未能匹配到任何候选方向 ID，未修改任何方向评分。",
                "grounding_status": g_status,
                "grounding_warning": g_warning,
            },
            False,
        )

    if fresh:
        sess["literature"] = fresh
    dirs.sort(key=lambda x: x.get("elo", 1200), reverse=True)
    sess["stage"] = "critique" if not sess["selected_direction_id"] else "commit"
    top = dirs[0]
    sess["messages"].append(
        {
            "id": uuid.uuid4().hex[:8],
            "role": "assistant",
            "content": (
                f"已完成虚拟审稿对抗与 Elo 排位（大模型深度评审）。"
                f"当前综合领跑：**方向 {top['letter']} · {top['title']}**（Elo {top['elo']}）。"
                + (f"（查新提示：{g_warning}）" if g_warning else "")
            ),
            "ts": _now(),
        }
    )
    sess["document_md"] = render_brainstorm_document(sess)
    saved = _save_session(sess)
    try:
        from . import project_hub

        project_hub.metabolize_brainstorm_session(saved)
    except Exception:
        pass
    return {
        **saved,
        "requires_model": False,
        "model_error": "",
        "grounding_status": g_status,
        "grounding_warning": g_warning,
    }, True


async def evolve_directions(session_id: str, req: EvolveReq) -> tuple[dict[str, Any], dict[str, Any], bool]:
    sess = get_session(session_id)
    if not sess:
        raise LookupError("找不到该头脑风暴会话。")
    parents = [d for d in sess["directions"] if d["id"] in req.direction_ids]
    if len(parents) < 2:
        raise ValueError("请至少勾选 2 个方向进行交叉融合演化。")

    next_letter = chr(ord("A") + min(25, len(sess["directions"])))
    parent_letters = "+".join(p["letter"] for p in parents)
    cfg = load_config().chat
    if not _can_call_model(cfg):
        return ({**sess, "requires_model": True, "model_error": MODEL_REQUIRED_MSG}, None, False)

    prompt = (
        "你是科研「假说演化智能体 (Evolution Agent)」。\n"
        f"原始科研议题：{sess['topic']}\n"
        f"待融合的父方向：{json.dumps(parents, ensure_ascii=False)}\n"
        f"用户额外融合偏好：{req.focus or '取长补短，重点化解各方向的审稿人质疑，提升可证伪性与顶会发表潜力'}\n\n"
        "请严格输出一个 JSON 对象（无额外文本），代表演化融合后的全新高阶科研方向：\n"
        '{"title":"融合后的精炼中文标题(<=28字)","angle":"融合演化","hypothesis":"融合后的可证伪核心假说(70-140字)",'
        '"method":"整合双方优势且弥补审稿漏洞的实验设计(70-140字)","literature_gap":"更清晰的创新定位与研究缺口(40-90字)",'
        '"critique":"融合方案仍需警惕的残留风险(40-90字)","next_step":"首个最小可验证实验步骤(30-70字)",'
        '"novelty":8,"feasibility":8,"impact":8}'
    )
    try:
        resp = await complete_chat(cfg, [{"role": "user", "content": prompt}], tools=None, max_tokens=1600, stream=False)
    except PrivacyBlockedError as exc:
        return ({**sess, "requires_model": True, "model_error": str(exc)}, None, False)
    except Exception as exc:
        return (
            {**sess, "requires_model": True, "model_error": f"融合演化模型调用失败（{str(exc)[:200]}），未写入任何伪方向。"},
            None,
            False,
        )
    try:
        obj = _extract_json_block(resp.text)
    except Exception:
        return (
            {**sess, "requires_model": True, "model_error": "模型返回的融合方向不是有效 JSON，未写入任何伪方向。"},
            None,
            False,
        )
    if not isinstance(obj, dict) or not str(obj.get("title") or "").strip():
        return (
            {**sess, "requires_model": True, "model_error": "模型未返回有效的融合方向对象，未写入任何伪方向。"},
            None,
            False,
        )

    nov = _clamp_score(obj.get("novelty"), 7)
    feas = _clamp_score(obj.get("feasibility"), 7)
    imp = _clamp_score(obj.get("impact"), 7)
    new_dir: dict[str, Any] = {
        "id": f"dir_{uuid.uuid4().hex[:8]}",
        "letter": next_letter,
        "title": str(obj["title"]).strip()[:64],
        "angle": f"融合演化 ({parent_letters})",
        "hypothesis": str(obj.get("hypothesis") or "").strip(),
        "method": str(obj.get("method") or "").strip(),
        "literature_gap": str(obj.get("literature_gap") or "").strip(),
        "critique": str(obj.get("critique") or "").strip(),
        "next_step": str(obj.get("next_step") or "").strip(),
        "novelty": nov,
        "feasibility": feas,
        "impact": imp,
        "elo": 1150 + nov * 3 + feas * 3 + imp * 3,
        "evolved_from": [p["id"] for p in parents],
    }

    sess["directions"].insert(0, new_dir)
    sess["stage"] = "evolve" if not sess["selected_direction_id"] else "commit"
    sess["messages"].append(
        {
            "id": uuid.uuid4().hex[:8],
            "role": "assistant",
            "content": f"已基于方向 **{parent_letters}** 演化出新方案：**方向 {new_dir['letter']} · {new_dir['title']}**（Elo {new_dir['elo']}），并自动更新至 `brainstorm.md`。",
            "ts": _now(),
        }
    )
    sess["document_md"] = render_brainstorm_document(sess)
    saved = _save_session(sess)
    return {**saved, "requires_model": False, "model_error": ""}, new_dir, True


async def discuss_session(session_id: str, req: DiscussReq) -> tuple[dict[str, Any], bool]:
    sess = get_session(session_id)
    if not sess:
        raise LookupError("找不到该头脑风暴会话。")
    user_text = req.message.strip()
    section = req.section.strip()
    now = _now()
    sess["messages"].append(
        {
            "id": uuid.uuid4().hex[:8],
            "role": "user",
            "content": user_text,
            "section": section,
            "ts": now,
        }
    )

    cfg = load_config().chat
    if not _can_call_model(cfg):
        return ({**sess, "requires_model": True, "model_error": MODEL_REQUIRED_MSG}, False)

    kb_block = ""
    try:
        from . import project_hub

        kb_block = project_hub.build_knowledge_context(sess.get("project_id") or "default", target="brainstorm", max_chars=1400)
    except Exception:
        kb_block = ""
    sys_prompt = (
        "你是 ProbeLab 科研头脑风暴协作者。请紧扣当前 `brainstorm.md` 活文档、项目持续知识代谢与候选方向，用精炼、严谨、可操作的中文回应用户讨论，"
        "避免空泛套话，直接给出可写入实验设计或论文立项的具体建议。"
        + (f"\n\n{kb_block}" if kb_block else "")
    )
    history = [{"role": "system", "content": sys_prompt}, {"role": "user", "content": f"当前 brainstorm.md：\n{sess['document_md'][:6000]}"}]
    for m in sess["messages"][-8:]:
        history.append({"role": m["role"], "content": m["content"]})
    try:
        resp = await complete_chat(cfg, history, tools=None, max_tokens=1600, stream=False)
        reply_text = (resp.text or "").strip()
    except PrivacyBlockedError as exc:
        return ({**sess, "requires_model": True, "model_error": str(exc)}, False)
    except Exception as exc:
        return (
            {**sess, "requires_model": True, "model_error": f"模型调用失败（{str(exc)[:200]}），未生成回复。"},
            False,
        )
    if not reply_text:
        return (
            {**sess, "requires_model": True, "model_error": "模型未返回有效回复，请重试。"},
            False,
        )

    sess["messages"].append(
        {
            "id": uuid.uuid4().hex[:8],
            "role": "assistant",
            "content": reply_text,
            "section": section or "补充讨论",
            "ts": _now(),
        }
    )
    sess["document_md"] = render_brainstorm_document(sess)
    return {**_save_session(sess), "requires_model": False, "model_error": ""}, True


def update_document(session_id: str, req: UpdateDocumentReq) -> dict[str, Any]:
    sess = get_session(session_id)
    if not sess:
        raise LookupError("找不到该头脑风暴会话。")
    if req.resync:
        sess["document_md"] = render_brainstorm_document(sess)
    elif req.document_md is not None:
        sess["document_md"] = req.document_md
    return _save_session(sess)


def promote_to_exploration(session_id: str) -> dict[str, Any]:
    """Promote the selected brainstorm direction directly into the project's Exploration tree."""
    sess = get_session(session_id)
    if not sess:
        raise LookupError("找不到该头脑风暴会话。")
    dirs = sess["directions"]
    chosen = next((d for d in dirs if d["id"] == sess["selected_direction_id"]), None) or (dirs[0] if dirs else None)
    if not chosen:
        raise ValueError("当前会话没有可推送的科研方向。")

    project_id = sess["project_id"] or "default"
    with storage.get_conn() as conn:
        conn.execute("BEGIN IMMEDIATE")
        row = conn.execute(
            "SELECT revision, space_json FROM exploration_spaces WHERE project_id = ?",
            (project_id,),
        ).fetchone()
        if row:
            rev = int(row["revision"]) + 1
            space = json.loads(row["space_json"])
        else:
            rev = 1
            space = {
                "profile": {"topics": [sess["discipline"]], "links": [], "notes": sess["topic"][:2000], "auto_followup": True},
                "nodes": [],
            }
        node_id = uuid.uuid4().hex
        task_body = (
            f"【来自科研头脑风暴 · 方向 {chosen['letter']}】{chosen['title']}\n\n"
            f"核心假说：{chosen['hypothesis']}\n\n"
            f"验证方案：{chosen['method']}\n\n"
            f"文献缺口：{chosen.get('literature_gap', '')}\n\n"
            f"审稿预警：{chosen.get('critique', '')}"
        )
        criteria = (
            f"1. 核验核心假说的文献查新与可复现基线；\n"
            f"2. 完成首个里程碑：{chosen.get('next_step', '产出原始指标表与消融对比')}；\n"
            f"3. 针对审稿风险给出量化响应与局限说明。"
        )
        node = {
            "id": node_id,
            "parent": "",
            "title": f"头脑风暴 · {chosen['title'][:60]}",
            "task": task_body,
            "criteria": criteria,
            "origin": "brainstorm",
            "dismissed": False,
            "files": [],
            "file_cid": "",
            "reference": (sess["literature"][0].get("doi") or sess["literature"][0].get("url") or "") if sess["literature"] else "",
        }
        space["nodes"].append(node)
        conn.execute(
            """
            INSERT INTO exploration_spaces (project_id, revision, space_json) VALUES (?, ?, ?)
            ON CONFLICT(project_id) DO UPDATE SET revision=excluded.revision, space_json=excluded.space_json
            """,
            (project_id, rev, json.dumps(space, ensure_ascii=False)),
        )
    return {"project_id": project_id, "node": node, "revision": rev}


async def roundtable_session(session_id: str, req: council.BrainstormRoundtableReq) -> tuple[dict[str, Any], dict[str, Any]]:
    """Run a multi-model roundtable discussion inside a Brainstorm session and sync into brainstorm.md."""
    sess = get_session(session_id)
    if not sess:
        raise LookupError("找不到该头脑风暴会话。")

    question = (req.question or "").strip() or f"请围绕「{sess['topic']}」对比现有候选方向，找出最具发表潜力的突破口并提出核心实验质疑。"
    dir_brief = "\n".join(
        f"- 方向 {d['letter']}（Elo {d.get('elo', 1200)}）：{d['title']} | 假说：{d['hypothesis'][:140]} | 审稿风险：{d.get('critique', '')[:100]}"
        for d in sess["directions"][:6]
    )
    lit_brief = "\n".join(
        f"- [{p['number']}] {p['title']} ({p.get('year') or ''})"
        for p in sess["literature"][:5]
    )
    kb_block = ""
    try:
        from . import project_hub

        kb_block = project_hub.build_knowledge_context(sess.get("project_id") or "default", target="brainstorm", max_chars=1400)
    except Exception:
        kb_block = ""
    context = (
        f"原始科研议题：{sess['topic']}\n"
        f"所属学科：{sess['discipline']}\n"
        + (f"讨论聚焦章节：{req.section}\n" if req.section else "")
        + (f"\n{kb_block}\n" if kb_block else "")
        + f"\n当前候选方向：\n{dir_brief or '暂无'}\n"
        + (f"\n已锚定文献：\n{lit_brief}" if lit_brief else "")
    )

    result = await council.run_roundtable(
        topic=question,
        context=context,
        profile_ids=req.profile_ids,
        enable_critique=req.enable_critique,
        synthesizer_id=req.synthesizer_id,
    )

    if result.get("requires_model") or not result.get("entries") or not result.get("synthesis"):
        return (
            {
                **sess,
                "requires_model": bool(result.get("requires_model")),
                "model_error": str(result.get("model_error") or council.MIN_LIVE_MODELS_ERROR),
            },
            result,
        )

    label = f"多模型圆桌 · {req.section}" if req.section else "多模型圆桌"
    now = _now()
    sess["messages"].append(
        {
            "id": uuid.uuid4().hex[:8],
            "role": "user",
            "content": question,
            "section": label,
            "ts": now,
        }
    )
    sess["messages"].append(
        {
            "id": uuid.uuid4().hex[:8],
            "role": "assistant",
            "content": result["synthesis"],
            "section": label,
            "roundtable": result,
            "ts": _now(),
        }
    )

    if req.promote_as_direction and int(result.get("live_count") or 0) >= 2 and result.get("synthesis"):
        next_letter = chr(ord("A") + min(25, len(sess["directions"])))
        max_elo = max((d.get("elo", 1200) for d in sess["directions"]), default=1200)
        models_label = "+".join(e["name"].split("·")[-1].strip()[:8] for e in result["entries"][:3])
        synth_clean = re.sub(r"[#*_`>]+", "", " ".join(str(result["synthesis"]).split())).strip()
        new_dir = {
            "id": f"dir_{uuid.uuid4().hex[:8]}",
            "letter": next_letter,
            "title": f"圆桌共识（{models_label}）：{sess['title'][:14]}",
            "angle": "多模型圆桌共识",
            "hypothesis": synth_clean[:220],
            "method": "按照多模型圆桌综合裁决中的分步对照与消融验证清单落地，优先完成最小可复现基线。",
            "literature_gap": "整合多模型交叉质询后的共识盲区与方法差异点。",
            "critique": "需逐条回应圆桌交叉质询阶段提出的统计显著性与边界失效风险。",
            "next_step": "按圆桌行动清单执行第一阶段基线与关键模块验证。",
            "novelty": 8,
            "feasibility": 8,
            "impact": 8,
            "elo": max_elo,
            "evolved_from": [e["profile_id"] for e in result["entries"]],
        }
        sess["directions"].insert(0, new_dir)

    sess["document_md"] = render_brainstorm_document(sess)
    saved = _save_session(sess)
    try:
        from . import project_hub

        project_hub.metabolize_roundtable_result(
            project_id=saved.get("project_id") or "default",
            conversation_id=saved["id"],
            title=saved.get("title") or "头脑风暴圆桌",
            result=result,
        )
        project_hub.metabolize_brainstorm_session(saved)
    except Exception:
        pass
    return {**saved, "requires_model": False, "model_error": ""}, result
