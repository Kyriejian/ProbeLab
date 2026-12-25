"""ProbeLab Scientific Brainstorm Studio: TapNow-inspired direction cards & living brainstorm.md
fused with Google AI Co-Scientist literature grounding, peer-review critique, and hypothesis evolution."""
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
from .tools import ToolExecutor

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
    ground_literature: bool = False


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


async def _fetch_grounding_papers(topic: str, limit: int = 6) -> list[dict[str, Any]]:
    query = _extract_query_terms(topic)
    if not query:
        return []
    try:
        executor = ToolExecutor(WORKSPACES_DIR / "default")
        res = await literature.search(
            executor,
            {"query": query, "sources": ["OpenAlex", "arXiv"], "limit": limit},
        )
        papers = res.get("papers") or []
        return [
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
            for i, p in enumerate(papers[:limit])
        ]
    except Exception:
        return []


def _fallback_directions(topic: str, discipline: str, lens: str, papers: list[dict[str, Any]]) -> list[dict[str, Any]]:
    cleaned_topic = re.sub(r"^(如何|怎样|请问|探索|研究|分析|基于|针对)", "", " ".join(topic.split())).strip("？?。，, ")
    short = (cleaned_topic or " ".join(topic.split()))[:16].rstrip("的与和及，,：: ")
    anchor = (
        f"结合检索到的 {len(papers)} 篇公开文献（如「{papers[0]['title'][:48]}」），现有方法在泛化边界与机制可解释性上仍存在明显缺口。"
        if papers
        else "尚未联网匹配到足够相近题录，建议进一步以英文核心术语补充 OpenAlex / arXiv 查新。"
    )
    templates: list[tuple[str, str, str, str, str, str, str, int, int, int, int]] = [
        (
            "A",
            f"机理重构：{short} 的可解释因果建模",
            "第一性原理 / 机理创新",
            f"针对「{short}」，现有端到端方法混淆了相关特征与关键因果变量；引入显式结构约束与反事实扰动后，可在分布外场景下显著降低误差。",
            "构建「基线模型 vs 结构约束模型」严格同划分对照实验，设计至少 2 组分布外/扰动压力测试并输出消融表与误差分解图。",
            anchor,
            "审稿风险：结构约束过强可能牺牲分布内拟合上限，必须用消融实验量化精度与泛化的帕累托前沿。",
            "先在小规模公开基准集上验证关键变量的反事实敏感度（1–2 天内可得初步结论）。",
            8, 8, 8, 1220,
        ),
        (
            "B",
            f"跨学科迁移：面向 {discipline} 的多尺度表征框架",
            "跨学科类比迁移",
            f"将物理学/信息论中的多尺度守恒或不确定性校准思想引入「{short}」，有望在低样本条件下同时提升预测准确度与置信区间可靠性。",
            "在低样本（10%/25%/50% 数据比例）梯度下对比传统方法与多尺度校准框架，报告主指标、ECE 校准误差与跨随机种子方差。",
            anchor,
            "审稿风险：跨学科类比容易停留在概念包装层面，需要给出清晰的数学等价或归纳偏置证明。",
            "完成核心损失函数/正则项的最小 PyTorch/Python 原型，并与强基线跑通 3 组随机种子。",
            9, 7, 9, 1235,
        ),
        (
            "C",
            f"反向假设：挑战「{short}」主流范式的极简高效基线",
            "反向质疑 / 瓶颈突破",
            f"主流方案在「{short}」上可能存在过度参数化或冗余计算；通过系统剥离复杂模块并重构数据质量与特征工程，极简架构即可逼近甚至超越 SOTA。",
            "按模块逐一剥离主流 SOTA 组件，绘制「参数量/算力耗时 vs 核心性能」缩放曲线，定位真正产生增益的核心因子。",
            anchor,
            "审稿风险：负结果或极简方案需要极高的数据覆盖面和严谨统计显著性检验（如 Bootstrap/配对检验），避免被质疑调参不足。",
            "复现 1–2 个主流公开基线并建立标准化评测脚本与耗时/显存统计基线。",
            7, 9, 8, 1210,
        ),
        (
            "D",
            f"闭环验证：面向「{short}」的新评测基准与失效诊断集",
            "数据与评测范式",
            f"当前针对「{short}」的评测过度依赖单一静态指标，掩盖了真实场景下的长尾失效模式；建立多维压力诊断套件将揭示现有模型的共性盲区。",
            "按失效成因构造分层诊断子集，评测 4+ 代表性基线模型，产出失效归因热力图与可复跑评测协议。",
            anchor,
            "审稿风险：纯基准类工作若缺少可操作的改进方法，容易被审稿人要求补充「如何修复盲区」的验证实验。",
            "收集并标注首批 50–100 个典型边界失败样例，统计主流方法的错误分布。",
            8, 8, 9, 1215,
        ),
    ]
    if lens == "contrarian":
        templates[0], templates[2] = templates[2], templates[0]
    elif lens == "cross_domain":
        templates[0], templates[1] = templates[1], templates[0]
    elif lens == "bottleneck":
        templates[0], templates[3] = templates[3], templates[0]

    result: list[dict[str, Any]] = []
    for idx, tpl in enumerate(templates):
        letter = chr(ord("A") + idx)
        _, title, angle, hyp, method, gap, critique, next_step, nov, feas, imp, elo = tpl
        result.append(
            {
                "id": f"dir_{uuid.uuid4().hex[:8]}",
                "letter": letter,
                "title": title,
                "angle": angle,
                "hypothesis": hyp,
                "method": method,
                "literature_gap": gap,
                "critique": critique,
                "next_step": next_step,
                "novelty": nov,
                "feasibility": feas,
                "impact": imp,
                "elo": elo,
                "evolved_from": [],
            }
        )
    return result


async def _llm_generate_directions(
    topic: str, discipline: str, lens: str, papers: list[dict[str, Any]], project_id: str = "default"
) -> list[dict[str, Any]] | None:
    from . import project_hub

    cfg = load_config().chat
    if not cfg.api_key.strip():
        return None
    lens_name, lens_desc = LENS_LABELS.get(lens, LENS_LABELS["multi_angle"])
    lit_context = "\n".join(
        f"[{p['number']}] {p['title']} ({p.get('year') or ''}, {p.get('venue') or ''}) {p.get('abstract', '')[:220]}"
        for p in papers[:6]
    ) or "（无外部检索题录，请基于学科常识分析，并明确标注需后续查新验证。）"
    kb_ctx = project_hub.build_knowledge_context(project_id, target="brainstorm", max_chars=1600)

    prompt = (
        "你是 ProbeLab 科研头脑风暴主理人（融合 TapNow 方向卡片架构与 Google AI Co-Scientist 假说生成与审稿机制）。\n"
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
        raw_list = _extract_json_block(resp.text)
        if not isinstance(raw_list, list) or not raw_list:
            return None
        out: list[dict[str, Any]] = []
        for idx, item in enumerate(raw_list[:4]):
            if not isinstance(item, dict):
                continue
            nov = _clamp_score(item.get("novelty"), 8)
            feas = _clamp_score(item.get("feasibility"), 7)
            imp = _clamp_score(item.get("impact"), 8)
            elo = 1150 + nov * 3 + feas * 3 + imp * 3
            out.append(
                {
                    "id": f"dir_{uuid.uuid4().hex[:8]}",
                    "letter": chr(ord("A") + idx),
                    "title": str(item.get("title") or f"科研方向 {chr(ord('A') + idx)}")[:60],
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
        return out or None
    except Exception:
        return None


async def create_session(req: CreateBrainstormReq) -> tuple[dict[str, Any], bool]:
    topic = req.topic.strip()
    if not topic:
        raise ValueError("请输入头脑风暴的研究议题或灵感。")
    if not storage.get_project(req.project_id):
        raise ValueError("找不到指定的科研项目。")

    papers = await _fetch_grounding_papers(topic, limit=6) if req.ground_literature else []
    llm_dirs = await _llm_generate_directions(topic, req.discipline, req.lens, papers, project_id=req.project_id)
    used_model = llm_dirs is not None
    directions = llm_dirs or _fallback_directions(topic, req.discipline, req.lens, papers)

    title = (topic[:34] + "…") if len(topic) > 36 else topic
    now = _now()
    intro_msg = (
        f"已围绕「{title}」生成 {len(directions)} 个互补科研方向"
        + (f"，并挂载了 {len(papers)} 篇公开文献作为查新锚点。" if papers else "。")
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
        "directions": directions,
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
    return _save_session(sess), used_model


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
        fresh = await _fetch_grounding_papers(sess["topic"], limit=6)
        if fresh:
            sess["literature"] = fresh

    used_model = False
    cfg = load_config().chat
    if cfg.api_key.strip():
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
        prompt = (
            "你是顶会/顶刊虚拟审稿人（参考 Google AI Co-Scientist Reflection & Tournament Elo 评审机制）。\n"
            f"研究议题：{sess['topic']}\n"
            + (f"{kb_block}\n\n" if kb_block else "")
            + f"待评审方向列表：{json.dumps(brief, ensure_ascii=False)}\n\n"
            "请严格输出 JSON 数组，为每个方向给出独立客观评分与最尖锐的审稿质疑，并给出相对 Elo 分数（1150-1350 之间，拉开强弱梯度）：\n"
            '[{"id":"dir_xxx","novelty":8,"feasibility":7,"impact":9,"elo":1265,"critique":"尖锐但具建设性的审稿质疑与改进建议(50-110字)"}]'
        )
        try:
            resp = await complete_chat(cfg, [{"role": "user", "content": prompt}], tools=None, max_tokens=2000, stream=False)
            parsed = _extract_json_block(resp.text)
            if isinstance(parsed, list):
                by_id = {str(x.get("id")): x for x in parsed if isinstance(x, dict) and x.get("id")}
                for d in dirs:
                    rev = by_id.get(d["id"])
                    if rev:
                        d["novelty"] = _clamp_score(rev.get("novelty"), d.get("novelty", 7))
                        d["feasibility"] = _clamp_score(rev.get("feasibility"), d.get("feasibility", 7))
                        d["impact"] = _clamp_score(rev.get("impact"), d.get("impact", 7))
                        try:
                            d["elo"] = max(1000, min(1500, int(round(float(rev.get("elo", d.get("elo", 1200)))))))
                        except Exception:
                            pass
                        if rev.get("critique"):
                            d["critique"] = str(rev["critique"]).strip()
                used_model = True
        except Exception:
            used_model = False

    if not used_model:
        # Deterministic scientific rigor tournament rubric when offline / no API key
        for d in dirs:
            if d["id"] not in target_ids:
                continue
            has_ctrl = any(k in (d.get("method") or "") for k in ("对照", "消融", "基线", "验证", "统计", "基准"))
            has_gap = len(d.get("literature_gap") or "") > 20
            bonus = (18 if has_ctrl else 0) + (12 if has_gap else 0)
            score_sum = d.get("novelty", 7) * 4 + d.get("feasibility", 7) * 4 + d.get("impact", 7) * 4
            d["elo"] = max(1120, min(1360, 1130 + score_sum + bonus))
            if not d.get("critique"):
                d["critique"] = "需进一步明确统计显著性检验标准与强基线对比口径，并核查是否已有相近预印本。"

    dirs.sort(key=lambda x: x.get("elo", 1200), reverse=True)
    sess["stage"] = "critique" if not sess["selected_direction_id"] else "commit"
    top = dirs[0]
    sess["messages"].append(
        {
            "id": uuid.uuid4().hex[:8],
            "role": "assistant",
            "content": (
                f"已完成虚拟审稿对抗与 Elo 排位（{'大模型深度评审' if used_model else '本机科学严谨度评估'}）。"
                f"当前综合领跑：**方向 {top['letter']} · {top['title']}**（Elo {top['elo']}）。"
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
    return saved, used_model


async def evolve_directions(session_id: str, req: EvolveReq) -> tuple[dict[str, Any], dict[str, Any], bool]:
    sess = get_session(session_id)
    if not sess:
        raise LookupError("找不到该头脑风暴会话。")
    parents = [d for d in sess["directions"] if d["id"] in req.direction_ids]
    if len(parents) < 2:
        raise ValueError("请至少勾选 2 个方向进行交叉融合演化。")

    next_letter = chr(ord("A") + min(25, len(sess["directions"])))
    parent_letters = "+".join(p["letter"] for p in parents)
    used_model = False
    new_dir: dict[str, Any] | None = None
    cfg = load_config().chat

    if cfg.api_key.strip():
        prompt = (
            "你是 Google AI Co-Scientist 风格的「假说演化智能体 (Evolution Agent)」。\n"
            f"原始科研议题：{sess['topic']}\n"
            f"待融合的父方向：{json.dumps(parents, ensure_ascii=False)}\n"
            f"用户额外融合偏好：{req.focus or '取长补短，重点化解各方向的审稿人质疑，提升可证伪性与顶会发表潜力'}\n\n"
            "请严格输出一个 JSON 对象（无额外文本），代表演化融合后的全新高阶科研方向：\n"
            '{"title":"融合后的精炼中文标题(<=28字)","angle":"融合演化","hypothesis":"融合后的可证伪核心假说(70-140字)",'
            '"method":"整合双方优势且弥补审稿漏洞的实验设计(70-140字)","literature_gap":"更清晰的创新定位与研究缺口(40-90字)",'
            '"critique":"融合方案仍需警惕的残留风险(40-90字)","next_step":"首个最小可验证实验步骤(30-70字)",'
            '"novelty":9,"feasibility":8,"impact":9}'
        )
        try:
            resp = await complete_chat(cfg, [{"role": "user", "content": prompt}], tools=None, max_tokens=1600, stream=False)
            obj = _extract_json_block(resp.text)
            if isinstance(obj, dict) and obj.get("title"):
                max_elo = max(p.get("elo", 1200) for p in parents)
                new_dir = {
                    "id": f"dir_{uuid.uuid4().hex[:8]}",
                    "letter": next_letter,
                    "title": str(obj["title"])[:64],
                    "angle": f"融合演化 ({parent_letters})",
                    "hypothesis": str(obj.get("hypothesis") or "").strip(),
                    "method": str(obj.get("method") or "").strip(),
                    "literature_gap": str(obj.get("literature_gap") or "").strip(),
                    "critique": str(obj.get("critique") or "").strip(),
                    "next_step": str(obj.get("next_step") or "").strip(),
                    "novelty": _clamp_score(obj.get("novelty"), 9),
                    "feasibility": _clamp_score(obj.get("feasibility"), 8),
                    "impact": _clamp_score(obj.get("impact"), 9),
                    "elo": min(1450, max_elo + 35),
                    "evolved_from": [p["id"] for p in parents],
                }
                used_model = True
        except Exception:
            used_model = False

    if new_dir is None:
        max_elo = max(p.get("elo", 1200) for p in parents)
        p0_head = str(parents[0]["title"]).split("：")[0].strip()[:10]
        p1_head = str(parents[1]["angle"]).split("/")[0].strip()[:10]
        new_dir = {
            "id": f"dir_{uuid.uuid4().hex[:8]}",
            "letter": next_letter,
            "title": f"融合假说（{parent_letters}）：{p0_head} × {p1_head}",
            "angle": f"融合演化 ({parent_letters})",
            "hypothesis": f"结合方向 {parents[0]['letter']} 的核心机理与方向 {parents[1]['letter']} 的方法优势，在保持可解释性与低资源开销的前提下，同步化解单一路线的泛化与审稿风险。{(' 补充聚焦：' + req.focus) if req.focus else ''}",
            "method": f"第一阶段执行方向 {parents[0]['letter']} 的核心对照实验，第二阶段叠加入方向 {parents[1]['letter']} 的消融与压力测试基准，输出统一统计检验表。",
            "literature_gap": parents[0].get("literature_gap") or "整合两条互补路线的文献空白，形成更难被单一基线替代的复合贡献。",
            "critique": "融合双路线可能增加实验复杂度，必须明确每一模块的独立边际收益（分步消融证明缺一不可）。",
            "next_step": f"先用最小公开数据集同时跑通 {parent_letters} 的核心模块联合消融实验。",
            "novelty": min(10, max(p.get("novelty", 7) for p in parents) + 1),
            "feasibility": max(6, min(p.get("feasibility", 7) for p in parents)),
            "impact": min(10, max(p.get("impact", 7) for p in parents) + 1),
            "elo": min(1450, max_elo + 28),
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
    return _save_session(sess), new_dir, used_model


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

    used_model = False
    reply_text = ""
    cfg = load_config().chat
    if cfg.api_key.strip():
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
            used_model = bool(reply_text)
        except Exception:
            used_model = False

    if not reply_text:
        focus_label = f"「{section}」" if section else "当前科研构想"
        reply_text = (
            f"已记录你关于{focus_label}的补充思考：「{user_text[:140]}」。\n"
            "建议从三个具体维度继续收敛：\n"
            "1. **明确对照基线**：锁定 1–2 个强公开基线与同一评估划分；\n"
            "2. **定义可证伪指标**：明确提升多少或出现何种反例即判定假说成立/推翻；\n"
            "3. **配置对话模型 API 后**，可对本节内容进行深度学术推演并自动改写 `brainstorm.md`。"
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
    return _save_session(sess), used_model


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

    if req.promote_as_direction and result.get("synthesis") and any(e.get("status") == "done" for e in result.get("entries") or []):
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
            "novelty": 9,
            "feasibility": 8,
            "impact": 9,
            "elo": min(1460, max_elo + 30),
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
    return saved, result
