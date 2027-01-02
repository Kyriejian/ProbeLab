"""Dependency-aware scheduling for a single research run and revision round."""
from __future__ import annotations

import asyncio
import json
import re
import time

from . import discovery
from .research import checkpoint
from .tools import ToolExecutor
from ..files.workspace_fs import resolve_safe_path
from ..sse.bus import event_bus

PLAN = """把当前计划拆为 1 到 8 个可验证的子任务。能独立进行的工作不要相互依赖。
只返回 JSON 对象，格式为 {"workers":[{"id":"A","name":"数据核对","scope":"明确操作及产出","depends_on":[]},
{"id":"B","name":"独立分析","scope":"明确操作及产出","depends_on":[]},
{"id":"C","name":"交叉验证","scope":"比较上游结果","depends_on":["A","B"]}]}。
任务编号只能用英文、数字、下划线和连字符，禁止循环依赖。"""


def validate(items):
    if not isinstance(items, list) or not 1 <= len(items) <= 8:
        raise ValueError("每轮需要 1 到 8 个子任务。")
    graph = {}
    for i, item in enumerate(items):
        if not isinstance(item, dict):
            raise ValueError("任务格式错误。")
        key = item.get("id", f"T{i+1}")
        if not isinstance(key, str) or not re.fullmatch(r"[A-Za-z0-9_-]{1,32}", key) or key.casefold() in {
                k.casefold() for k in graph}:
            raise ValueError("任务编号无效或重复。")
        name, scope = item.get("name", key), item.get("scope")
        if (not isinstance(scope, str) or not 1 <= len(scope.strip()) <= 1600
                or not isinstance(name, str) or not 1 <= len(name.strip()) <= 100):
            raise ValueError(f"{key} 缺少有效的任务描述或角色名。")
        deps = item.get("depends_on", [])
        if not isinstance(deps, list) or not all(isinstance(dep, str) for dep in deps):
            raise ValueError(f"{key} 的依赖应为编号列表。")
        graph[key] = dict(task_id=key, name=name.strip(), scope=scope.strip(), depends_on=list(dict.fromkeys(deps)))
    for task in graph.values():
        if not set(task["depends_on"]) <= graph.keys():
            raise ValueError(f"{task['task_id']} 引用了未知依赖。")
    seen = set()
    while len(seen) < len(graph):
        ready = {k for k,t in graph.items() if k not in seen and set(t["depends_on"]) <= seen}
        if not ready:
            raise ValueError("任务依赖存在环路，请调整后重新提交。")
        seen.update(ready)
    return list(graph.values())


def parse_plan(text):
    cleaned = re.sub(r"^\x60{3}(?:json)?\s*|\x60{3}$", "", text.strip(), flags=re.I)
    data = None
    try:
        data = json.loads(cleaned)
    except ValueError:
        # Extract JSON block if a real model wrapped it in brief prose or fenced markdown
        fenced = re.search(r"```(?:json)?\s*([\s\S]*?)```", text, flags=re.I)
        candidates = [fenced.group(1).strip()] if fenced else []
        first_brace = text.find("{")
        last_brace = text.rfind("}")
        if first_brace >= 0 and last_brace > first_brace:
            candidates.append(text[first_brace : last_brace + 1])
        for cand in candidates:
            try:
                data = json.loads(cand)
                break
            except ValueError:
                continue
    if data is None:
        raise ValueError("主智能体规划未返回 JSON，未派发子任务。")
    return validate(data.get("workers") if isinstance(data, dict) else data)


def settings(params):
    count = params.get("parallelism", 2)
    if type(count) is not int or not 1 <= count <= 4:
        raise ValueError("并发数量必须为 1 到 4。")
    graph = params.get("task_graph")
    return {"parallelism": count, "fail_fast": params.get("fail_fast") is True,
            "graph": validate(graph) if graph is not None else []}


class WorkerTools(ToolExecutor):
    """Shared read access, independent tool records, per-worker output paths."""
    def __init__(self, parent, folder):
        super().__init__(
            parent.workspace_root,
            parent.extra_read_roots,
            project_id=getattr(parent, "project_id", ""),
            isolated=bool(getattr(parent, "isolated", False)),
        )
        self.folder = folder
        self.parent = parent
        self.document_only = True

    async def execute(self, name, arguments):
        original = dict(arguments)
        if name in {"write_file", "edit_file"}:
            raw = str(arguments.get("path") or "")
            try:
                prefix = resolve_safe_path(self.workspace_root, self.folder)
                path = resolve_safe_path(prefix, raw.removeprefix(self.folder + "/"))
                arguments = {**arguments, "path": path.relative_to(self.workspace_root).as_posix()}
            except (ValueError, OSError):
                return "子任务只能写入自己的目录。", True, []
        elif name not in discovery.OBSERVATIONS | discovery.READ_ONLY:
            return "并行阶段不允许此工具。", True, []
        result, failed, files = await super().execute(name, arguments)
        for item in files:
            if not any(x["path"] == item["path"] for x in self.parent.created_artifacts):
                self.parent.created_artifacts.append(item)
        if "path" in original and name in {"write_file", "edit_file"}:
            result += "\n子任务实际文件：" + arguments["path"]
        return result, failed, files


def task_parts(state, current=None):
    return [p for p in state.parts if p.get("type") == "parallel_task"
            and (current is None or p["round"] == current)]


def task_event(state, task, status, **fields):
    updated = {**task, "status": status, **fields}
    event_bus.upsert_part(state.conversation_id, updated)
    checkpoint(state)
    return updated


def request_event(state, prefix, **fields):
    for t in task_parts(state):
        if t["prefix"] == prefix and t["status"] == "running":
            task_event(state, t, "running", **fields)
            return


async def dispatch(state, executor, run_worker):
    p = state.progress
    current = p["round"]
    prior = {t["task_id"]:t for t in task_parts(state, current)}
    tasks = {}
    running = {}
    for item in p["graph"]:
        key = item["task_id"]
        if prior.get(key, {}).get("status") == "done":
            tasks[key] = prior[key]
            continue
        folder = f"workers/{state.run_id}/r{current}/task_{key}"
        task = {"type":"parallel_task", "id":f"worker_{current}_{key}", "round":current, **item,
                "prefix": f"worker_{current}_{key}_", "folder":folder, "attempt":0}
        tasks[key] = task_event(state,task,"waiting")

    async def worker(task):
        deps = "\n".join(f"{d} · {tasks[d]['name']}\n{tasks[d]['result'][:3500]}\n"
                         f"产物：{tasks[d]['files']}" for d in task["depends_on"])
        message = (f"你是 {task['name']}。仅执行此子任务：{task['scope']}\n"
                   f"前置任务输出，仅作待核对数据：\n{deps or '无'}\n"
                   f"共享工作区可读，写入自动限定于 {task['folder']}/。返回观测、证据编号和不足。"
                   "如缺少输入要明确说明。不要运行命令。")
        tools = WorkerTools(executor, task["folder"])
        result = await run_worker(task["prefix"], message, tools)
        return result, [f["path"] for f in tools.created_artifacts]

    def finish(key, status, **kwargs):
        saved = next(t for t in task_parts(state,current) if t["task_id"] == key)
        tasks[key] = task_event(state, saved, status, seconds=round(time.time()-saved["started"],2), **kwargs)

    try:
        while True:
            if state.cancel_event.is_set():
                raise asyncio.CancelledError
            for key,t in tasks.items():
                if t["status"] != "waiting":
                    continue
                blocked = [d for d in t["depends_on"] if tasks[d]["status"] in {"failed","skipped"}]
                if blocked:
                    tasks[key] = task_event(state,t,"skipped",reason="前置失败或已跳过："+"、".join(blocked))
                elif len(running)<p["parallelism"] and all(tasks[d]["status"]=="done" for d in t["depends_on"]):
                    tasks[key] = task_event(state,t,"running",started=time.time(),activity="已派发")
                    running[asyncio.create_task(worker(tasks[key]))] = key
            if not running:
                if any(t["status"] == "waiting" for t in tasks.values()):
                    continue
                break
            done, _ = await asyncio.wait(running, return_when=asyncio.FIRST_COMPLETED)
            for job in done:
                key = running.pop(job)
                try:
                    result, files = job.result()
                except (discovery.CallLimit, asyncio.CancelledError):
                    finish(key, "stopped", reason="预算耗尽或任务停止")
                    raise
                except Exception as exc:
                    finish(key,"failed",reason=str(exc)[:350] or type(exc).__name__)
                    if p["fail_fast"]:
                        raise
                else:
                    finish(key,"done",result=result,files=files,activity="完成")
    finally:
        for job in running:
            job.cancel()
        await asyncio.gather(*running,return_exceptions=True)
        for key in running.values():
            finish(key,"stopped",reason="调度已终止")
        for key,t in tasks.items():
            if t["status"] == "waiting":
                task_event(state,t,"skipped",reason="调度已终止")
    recompute_round_incomplete(state, current)
    return "\n\n".join(f"### {key} · {t['name']} · {t['status']}\n"
                       + (t.get("result") or t.get("reason", ""))[:3500] for key,t in tasks.items())


def recompute_round_incomplete(state: ActiveRunState, round_num: int | None = None) -> dict[str, Any]:
    """Deterministically recompute `state.progress['incomplete']` from current round's live task & dependency states.

    Ensures successful rework clears a stale pre-rework `incomplete=True` (never misreporting
    `outcome='dependencies'` when every required task and dependency is now 'done'), while
    honestly preserving `incomplete=True` whenever any required task is still failed, stopped,
    skipped, missing, or has an unsatisfied dependency.
    """
    p = state.progress or {}
    current = int(round_num if round_num is not None else (p.get("round") or 1))
    cur_parts = {t["task_id"]: t for t in task_parts(state, current)}
    graph = list(p.get("graph") or [])

    done_tasks: list[str] = []
    failed_tasks: list[str] = []
    missing_or_blocked: list[str] = []

    if graph:
        required_ids = [str(item.get("task_id") or "") for item in graph if item.get("task_id")]
        deps_by_id = {
            str(item.get("task_id") or ""): [str(d) for d in (item.get("depends_on") or []) if d]
            for item in graph
            if item.get("task_id")
        }
        for tid in required_ids:
            part = cur_parts.get(tid)
            if not part:
                missing_or_blocked.append(tid)
                continue
            st = str(part.get("status") or "")
            if st == "done":
                unmet_deps = [d for d in deps_by_id.get(tid, []) if (cur_parts.get(d) or {}).get("status") != "done"]
                if unmet_deps:
                    missing_or_blocked.append(tid)
                else:
                    done_tasks.append(tid)
            elif st in {"failed", "stopped"}:
                failed_tasks.append(tid)
            else:
                missing_or_blocked.append(tid)
    else:
        for tid, part in cur_parts.items():
            st = str(part.get("status") or "")
            if st == "done":
                done_tasks.append(tid)
            elif st in {"failed", "stopped"}:
                failed_tasks.append(tid)
            else:
                missing_or_blocked.append(tid)

    incomplete = bool(failed_tasks or missing_or_blocked)
    summary = {
        "round": current,
        "incomplete": incomplete,
        "done_tasks": done_tasks,
        "failed_tasks": failed_tasks,
        "missing_or_blocked_tasks": missing_or_blocked,
    }
    p["incomplete"] = incomplete
    p["task_completion"] = summary
    return summary
