"""Durable project watches. One lease per refresh, no automatic replay after a crash."""
from __future__ import annotations

import asyncio
import datetime as dt
import json
import logging
import re
import time
import uuid
from contextlib import asynccontextmanager
from typing import Literal

from pydantic import BaseModel, Field

from .. import storage
from ..config import load_config
from ..sse.bus import event_bus
from . import doi_review, exploration, literature
from .tools import ToolExecutor
from .watch_clock import WatchClock

_clock=WatchClock()

_pending: dict[str, asyncio.Task] = {}


class SourceThrottle(ValueError):
    """The selected public indexes could not supply any records due to rate limiting."""


def active_run(row):
    """The same conversation may have a later, user-initiated turn."""
    if not row["active_cid"]:
        return None
    state = event_bus.get_run(row["active_cid"])
    history = json.loads(row["history_json"])
    if state and history and history[0].get("run_id") == state.run_id:
        return state
    return None


class Schedule(BaseModel):
    enabled: bool = False
    mode: Literal["local", "literature", "model"] = "local"
    minutes: int = Field(default=360, ge=15, le=10080)
    daily: int = Field(default=3, ge=1, le=24)
    query: str = Field(default="", max_length=300)
    sources: list[str] = Field(default_factory=lambda: ["OpenAlex", "arXiv"], max_length=4)
    autostart: bool = False
    calls: int = Field(default=12, ge=5, le=40)
    parallel: bool = False
    min_interval: int = Field(default=0, ge=0, le=300)
    compact_doi: bool = False
    auto_fulltext: bool = False
    audit_next: bool = False
    recover: bool = False


def day_key(now):
    return dt.datetime.fromtimestamp(now, dt.timezone.utc).date().isoformat()


def pending_resume(db, row):
    """A single automatic resume may continue only the exact scheduled assistant message."""
    if not row or not row["next_at"] or row["lease"]:
        return None
    cfg = Schedule.model_validate_json(row["config_json"])
    if not (cfg.enabled and cfg.autostart and cfg.recover):
        return None
    history=json.loads(row["history_json"])
    entry=history[0] if history else {}
    if not entry.get("can_recover") or entry.get("resumed_at") or not entry.get("message_id"):
        return None
    recent=db.execute("""SELECT id, parts_json, json_extract(metadata_json,'$.status') AS status
        FROM messages WHERE conversation_id=? ORDER BY created_at DESC, rowid DESC LIMIT 1""",
        (entry["cid"],)).fetchone()
    if not recent or recent["id"]!=entry["message_id"] or recent["status"] not in {"error","interrupted"}:
        return None
    p=next((item for item in json.loads(recent["parts_json"]) if item.get("type")=="research_progress"),{})
    if (p.get("run_id") != entry.get("run_id") or not p.get("unattended") or not p.get("retryable")
            or p.get("parallel") or not p.get("retry_at") or p.get("model") != load_config().chat.model):
        return None
    required={"prepare":5,"plan":4,"work":3,"review":2,"deliver":1}.get(p.get("phase"),999)
    if p["max_calls"] - p["calls"] < required:
        return None
    return p["retry_at"], history


def resume_if_due(project_id, now):
    from .runtime import resume_research
    with storage.get_conn() as db:
        db.execute("BEGIN IMMEDIATE")
        row=db.execute("SELECT * FROM exploration_schedules WHERE project_id=?",(project_id,)).fetchone()
        pending=pending_resume(db,row)
        if not pending or pending[0]>now:
            return
        history=pending[1]
        entry=history[0]
        if event_bus.get_run(entry["cid"]):
            return
        entry["resumed_at"]=now
        db.execute("UPDATE exploration_schedules SET active_cid=?, history_json=? WHERE project_id=?",
                   (entry["cid"],json.dumps(history,ensure_ascii=False),project_id))
    try:
        resume_research(entry["cid"],entry["run_id"])
    except ValueError:
        # The original task and its work remain available for manual recovery.
        return


def read(project_id):
    with storage.get_conn() as db:
        row = db.execute("SELECT * FROM exploration_schedules WHERE project_id=?", (project_id,)).fetchone()
        pending=pending_resume(db,row)
    if not row:
        return dict(config=Schedule().model_dump(), wake=_clock.event, next_at=0, last_at=0, runs=0,
                    busy=False, history=[], active_cid="", failures=0, resume_at=0, local_doi=doi_review.available())
    active = active_run(row)
    history = json.loads(row["history_json"])
    if any(item.get("message_id") for item in history):
        with storage.get_conn() as db:
            for item in history:
                if not item.get("message_id"):
                    continue
                m = db.execute("SELECT json_extract(metadata_json,'$.status') FROM messages WHERE id=?",
                               (item["message_id"],)).fetchone()
                item["status"] = m[0] if m else "removed"
    return dict(config=Schedule.model_validate_json(row["config_json"]).model_dump(), wake=_clock.event,
                resume_at=pending[0] if pending else 0, local_doi=doi_review.available(),
                next_at=row["next_at"], last_at=row["last_at"],
                runs=row["runs"] if row["day"] == day_key(time.time()) else 0,
                busy=bool(row["lease"]), history=history,
                active_cid=active.conversation_id if active else "", failures=row["failures"])


def configure(project_id, cfg):
    cfg.query = cfg.query.strip()
    if cfg.enabled:
        if cfg.audit_next and not cfg.auto_fulltext:
            raise ValueError("跨周期稳定性检验仅用于本机全文分析。")
        if not cfg.sources or not set(cfg.sources) <= literature.SOURCES.keys():
            raise ValueError("请选择有效的学术数据库。")
        if cfg.mode == "literature" and not cfg.query:
            raise ValueError("请明确填写可向所选文献库发送的公开关键词。")
        if cfg.mode != "literature":
            profile = exploration.read(project_id)["profile"]
            if not (profile["topics"] or profile["notes"]):
                raise ValueError("先保存研究主题或背景。")
        if cfg.mode == "local" and cfg.autostart:
            raise ValueError("本地模板仅生成候选。")
        if cfg.auto_fulltext and (cfg.mode!="literature" or not cfg.autostart or cfg.parallel
                                  or cfg.compact_doi or cfg.recover):
            raise ValueError("后台全文分析需要单独授权文献计划，不能混用题录或云端恢复选项。")
        if cfg.compact_doi:
            if cfg.mode != "literature" or "Crossref" not in cfg.sources or not cfg.autostart or cfg.parallel:
                raise ValueError("本机核验仅适用于已授权自动执行且启用 Crossref 的串行文献计划。")
            if not doi_review.available():
                raise ValueError("未发现本机题录匹配组件。")
        if not (cfg.compact_doi or cfg.auto_fulltext) and (cfg.autostart or cfg.mode == "model") and not load_config().chat.api_key.strip():
            raise ValueError("请先配置对话模型。")
    with storage.get_conn() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT lease,active_cid,history_json FROM exploration_schedules WHERE project_id=?", (project_id,)).fetchone()
        if row and row["lease"] and cfg.enabled:
            raise ValueError("正在刷新，请等待完成或关闭后台探索。")
        if row:
            old=json.loads(row["history_json"])
            if old and old[0].get("can_recover"):
                old[0]["can_recover"]=False
                db.execute("UPDATE exploration_schedules SET history_json=? WHERE project_id=?",
                           (json.dumps(old,ensure_ascii=False),project_id))
        db.execute("""INSERT INTO exploration_schedules(project_id,config_json,next_at) VALUES(?,?,?)
            ON CONFLICT(project_id) DO UPDATE SET config_json=excluded.config_json,next_at=excluded.next_at,
            failures=0, lease=''""", (project_id, cfg.model_dump_json(), time.time()+60*cfg.minutes if cfg.enabled else 0))
    if row and not cfg.enabled:
        pending = _pending.get(row["lease"])
        if pending and not pending.done():
            pending.cancel()
        if active_run(row):
            event_bus.cancel_run(row["active_cid"])
    return read(project_id)


def claim(project_id, manual, now):
    with storage.get_conn() as db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM exploration_schedules WHERE project_id=?", (project_id,)).fetchone()
        if not row or not row["next_at"] or (not manual and row["next_at"] > now):
            raise ValueError("后台探索未开启或尚未到期。")
        if row["lease"] or active_run(row):
            raise ValueError("该项目已有后台研究或刷新在运行。")
        if pending_resume(db,row):
            raise ValueError("限流后等待恢复，暂不创建重复任务。")
        cfg = Schedule.model_validate_json(row["config_json"])
        key = day_key(now)
        runs = row["runs"] if row["day"] == key else 0
        if not cfg.enabled or runs >= cfg.daily:
            raise ValueError("已关闭或已达今日刷新上限，按 UTC 日期重置。")
        due = now + cfg.minutes*60
        if runs + 1 >= cfg.daily:
            due = max(due, (int(now)//86400+1)*86400)
        lease = uuid.uuid4().hex
        db.execute("""UPDATE exploration_schedules SET lease=?,next_at=?,last_at=?,day=?,runs=?,active_cid=''
                      WHERE project_id=?""", (lease,due,now,key,runs+1,project_id))
        return cfg, lease


def identity(item):
    return re.sub(r"[\W_]", "", (item.get("reference") or item["title"]).casefold())


async def suggest(project_id, cfg):
    space = exploration.read(project_id)
    profile = space["profile"]
    if cfg.mode == "literature":
        # Only the user-provided query goes to the selected public indices.
        executor = ToolExecutor(storage.get_project(project_id)["cwd"])
        result = await literature.search(executor, {"query":cfg.query, "sources":cfg.sources, "limit":10})
        if not result["counts"] and cfg.auto_fulltext:
            from . import replication
            if (cfg.query.strip().casefold()==replication.CASE.casefold() and "Crossref" in cfg.sources
                    and await asyncio.to_thread(replication.cached_case)):
                return [dict(title="Palmer penguins · The R Journal",reference=replication.CASE,
                             task="核对之前保存的期刊论文与作者数据，复算 PCA 及分组相关。",
                             criteria="按固定文件指纹核对原文、数据与舍入差异。",
                             cached_source=True)],space["revision"]
        if not result["counts"]:
            if "HTTP 429" in result.get("errors",{}).values():
                raise SourceThrottle
            raise ValueError("所有文献源都未响应。")
        suggestions = []
        for paper in result["papers"]:
            ref = paper.get("doi") or paper.get("url") or paper["title"]
            if cfg.auto_fulltext:
                url=paper.get("url") or ""
                if re.fullmatch(r"https://arxiv\.org/(?:abs|pdf)/\d{4}\.\d{4,5}(?:v\d+)?(?:\.pdf)?",url,re.I):
                    ref=url
                elif not literature._doi(ref):
                    continue
                suggestions.append(dict(title=paper["title"][:140],reference=ref,
                    task=f"读取公开论文 {ref}，提取实验方案并核对可复算指标。",
                    criteria="核对全文页码与数据来源，保留缺失项和复算差异。"))
                continue
            suggestions.append(dict(title=paper["title"][:140],reference=ref,
                task=f"围绕公开关键词 {cfg.query}，核对题录「{paper['title']}」及其来源 {ref}。"
                     "有 DOI 时优先用 resolve_doi 解析（仅当启用 Crossref），另用一次题名检索交叉比对。"
                     "只核查指定记录的元数据，不扩展到其他论文或实验结果。检索排序与卷期无关。",
                criteria="核对题名、作者、年份和可用的卷期页码、DOI。标明数据库、缺失字段与证据范围，同源复查须注明。"))
    elif cfg.mode == "model":
        req = exploration.Change(action="model",revision=space["revision"])
        suggestions = await exploration.model_suggestions(profile,None,req,None)
    else:
        suggestions = []
        for topic in profile["topics"] or [""]:
            local = {**profile,"topics":[topic] if topic else []}
            suggestions.extend(exploration.local_suggestions(local,None,[]))
    return suggestions, space["revision"]


def append(project_id, lease, cfg, suggestions, revision):
    with storage.get_conn() as db:
        db.execute("BEGIN IMMEDIATE")
        if not db.execute("SELECT 1 FROM exploration_schedules WHERE project_id=? AND lease=?",
                          (project_id,lease)).fetchone():
            return [], revision
        row = db.execute("SELECT * FROM exploration_spaces WHERE project_id=?", (project_id,)).fetchone()
        if revision != (row["revision"] if row else 0):
            raise ValueError("研究背景发生变化，本轮不写入过期候选。")
        space = json.loads(row["space_json"]) if row else {"profile":exploration.Profile().model_dump(),"nodes":[]}
        nodes = space["nodes"]
        seen = {identity(n) for n in nodes}
        added = []
        for item in suggestions:
            signature = identity(item)
            if not signature or signature in seen:
                continue
            if len(nodes) >= 500:
                raise ValueError("探索树已达节点上限。")
            seen.add(signature)
            node = {**item, "origin":"watch_"+cfg.mode, "created":time.time(), "id":uuid.uuid4().hex,
                    "parent":"", "dismissed":False, "files":[], "file_cid":""}
            nodes.append(node)
            added.append(node)
            if len(added) == (1 if cfg.auto_fulltext else 3):
                break
        if added:
            revision += 1
            db.execute("""INSERT INTO exploration_spaces VALUES(?,?,?) ON CONFLICT(project_id)
                DO UPDATE SET revision=excluded.revision,space_json=excluded.space_json""",
                (project_id,revision,json.dumps(space, ensure_ascii=False)))
        return added, revision


async def start_research(project_id, cfg, node, revision):
    from .runtime import execute_conversation_turn
    conv = storage.create_conversation(project_id=project_id, title="后台探索 · "+node["title"][:80],
        workspace_mode="auto_discovery", execution_style="loop", topology="novix_5_agent",
        metadata={"background":True})
    if cfg.auto_fulltext:
        launched=await execute_conversation_turn(conversation_id=conv["id"],user_text=node["task"],mode_params={
            "candidate_id":node["id"],"candidate_revision":revision,"candidate_approved":True,
            "replication":{"method":"auto","identifier":node["reference"],"ocr":"auto"}})
        return {"cid":conv["id"],"run_id":launched["run_id"],"message_id":launched["assistant_message"]["id"]}
    launched = await execute_conversation_turn(conversation_id=conv["id"],user_text=node["task"],mode_params={
        "candidate_id":node["id"], "candidate_revision":revision, "candidate_approved":True,
        "criteria":node["criteria"], "sources":cfg.sources, "max_rounds":2, "max_calls":cfg.calls,
        "unattended":True, "parallel":cfg.parallel, "parallelism":2,
        "min_interval": cfg.min_interval,
        "audit_doi": literature._doi(node.get("reference")) if cfg.compact_doi else "",
    })
    return {"cid":conv["id"], "run_id":launched["run_id"], "message_id":launched["assistant_message"]["id"]}


async def refresh(project_id, manual=False):
    cfg, lease = claim(project_id,manual,time.time())
    entry = {"time":time.time(), "mode":cfg.mode, "added":0, "cid":"", "error":""}
    try:
        if cfg.audit_next:
            from . import watch_audit
            try:
                audit=await asyncio.to_thread(watch_audit.previous,project_id)
                if audit:
                    entry["audit"]=audit
                    entry["notice"]=(f"上一轮 {audit['method'].upper()} 按行重采样 {audit['valid']}/200 次有效，"
                                     f"中间 95% 范围 {audit['low']:.5g} 至 {audit['high']:.5g}。仅作稳定性诊断。")
            except (OSError,ValueError,KeyError,TypeError):
                entry["notice"]="上轮输入已变化或超出复核范围，跳过重采样。"
            with storage.get_conn() as db:
                if not db.execute("SELECT 1 FROM exploration_schedules WHERE project_id=? AND lease=?",(project_id,lease)).fetchone():
                    return read(project_id)
        _pending[lease] = asyncio.create_task(suggest(project_id,cfg))
        suggestions, revision = await asyncio.wait_for(_pending[lease], timeout=210)
        if cfg.auto_fulltext:
            entry["source_mode"]="verified_local" if any(s.pop("cached_source",False) for s in suggestions) else "online"
            if entry["source_mode"]=="verified_local":
                entry["notice"]=entry.get("notice","")+"本轮检索不可用，使用指纹已核验的本地论文及表格，未更新在线题录。"
        added, revision = append(project_id,lease,cfg,suggestions,revision)
        entry["added"] = len(added)
        if added and cfg.autostart:
            if cfg.compact_doi and not literature._doi(added[0].get("reference")):
                entry["notice"] = "首个候选无 DOI，仅保留候选，未请求模型。"
            else:
                entry.update(await start_research(project_id,cfg,added[0],revision))
                entry["can_recover"]=cfg.recover and not cfg.compact_doi and not cfg.parallel and not cfg.auto_fulltext
                if cfg.auto_fulltext:
                    entry["audit_requested"]=cfg.audit_next
                    entry["notice"]=entry.get("notice","")+"已派发本机全文分析。请打开任务核对复算结果或数据缺口。"
    except asyncio.CancelledError:
        entry["error"] = "刷新被中断"
        if asyncio.current_task().cancelling():
            raise
    except SourceThrottle:
        entry["error"]="文献数据库限流 (HTTP 429)，本次未发起模型请求。"
    except Exception as exc:
        # Keep provider messages, credentials and profile content out of persistent diagnostics.
        entry["error"] = "刷新未完成，请检查模型、文献源或项目状态（"+type(exc).__name__+"）"
    finally:
        _pending.pop(lease,None)
        with storage.get_conn() as db:
            db.execute("BEGIN IMMEDIATE")
            old = db.execute("SELECT * FROM exploration_schedules WHERE project_id=? AND lease=?",
                             (project_id,lease)).fetchone()
            if old:
                failures = old["failures"]+1 if entry["error"] else 0
                if failures>=3:
                    cfg.enabled = False
                history = [entry,*json.loads(old["history_json"])][:20]
                db.execute("""UPDATE exploration_schedules SET lease='',active_cid=?,failures=?,history_json=?,
                    next_at=?,config_json=? WHERE project_id=? AND lease=?""",
                    (entry["cid"],failures,json.dumps(history,ensure_ascii=False),
                     old["next_at"] if cfg.enabled else 0,cfg.model_dump_json(),project_id,lease))
    return read(project_id)


async def tick():
    with storage.get_conn() as db:
        waiting=db.execute("""SELECT project_id FROM exploration_schedules WHERE next_at>0 AND lease=''
            AND json_extract(history_json,'$[0].can_recover')=1
            AND json_extract(history_json,'$[0].resumed_at') IS NULL""").fetchall()
        due = db.execute("""SELECT project_id FROM exploration_schedules
            WHERE next_at>0 AND next_at<=? AND lease='' ORDER BY next_at""",(time.time(),)).fetchall()
    for row in waiting:
        resume_if_due(row["project_id"],time.time())
    slots = asyncio.Semaphore(2)
    async def handle(row):
        try:
            async with slots:
                await refresh(row["project_id"])
        except ValueError:
            return
        except Exception:
            logging.getLogger(__name__).exception("Project watch failed")
    await asyncio.gather(*(handle(row) for row in due))


@asynccontextmanager
async def service():
    async def loop():
        next_poll=0
        while True:
            interrupted=_clock.poll()
            if interrupted or time.monotonic()>=next_poll:
                try:
                    # One catch-up scan. The ordinary lease, daily cap and dedup still apply.
                    await tick()
                    if _clock.event:
                        _clock.event["checked"]=True
                except Exception:
                    logging.getLogger(__name__).exception("Background exploration tick failed")
                next_poll=time.monotonic()+15
            await asyncio.sleep(5)
    runner = asyncio.create_task(loop())
    try:
        yield
    finally:
        runner.cancel()
        await asyncio.gather(runner,return_exceptions=True)
