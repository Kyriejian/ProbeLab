"""Direct research commands and shared live events for model tools."""
import asyncio
import datetime as dt
import json
import re
import uuid
from typing import Any

from .. import storage
from ..files.workspace_fs import resolve_safe_path
from ..sse.bus import ActiveRunState, event_bus
from .tools import ToolExecutor


def checkpoint(state: ActiveRunState):
    storage.update_message(state.assistant_message_id, parts=list(state.parts))


def artifact_events(state: ActiveRunState, artifacts: list[dict]):
    for artifact in artifacts:
        event_bus.upsert_part(state.conversation_id, {
            "id": "artifact_" + artifact["path"], "type": "artifact", **artifact,
        })


def search_event(state: ActiveRunState, result: dict):
    event_bus.upsert_part(state.conversation_id, {
        "id": "sources_" + uuid.uuid4().hex, "type": "sources", "result": result,
    })


async def request_execution(state: ActiveRunState, tool: dict, executor: ToolExecutor) -> bool:
    future = asyncio.get_running_loop().create_future()
    args = tool["input"]
    script = args.get("script_path") if tool["name"] == "run_python" else None
    if script:
        target = resolve_safe_path(executor.workspace_root, script)
        if target.stat().st_size > 256_000:
            raise ValueError("脚本超过预览上限，请拆分后再运行。")
        preview = target.read_text(encoding="utf-8-sig")
    elif tool["name"] == "run_self_healing_analysis":
        preview = json.dumps(
            {"file_path": args.get("file_path"), "task_spec": args.get("task_spec")},
            ensure_ascii=False,
            indent=2,
        )
    else:
        preview = str(args.get("command") if tool["name"] == "run_shell" else args.get("code"))
    state.approvals[tool["id"]] = future
    try:
        event_bus.upsert_part(state.conversation_id, {**tool, "status": "pending", "preview": preview})
        checkpoint(state)
        allowed = await asyncio.wait_for(future, timeout=600)
        if allowed and script and resolve_safe_path(executor.workspace_root, script).read_text(encoding="utf-8-sig") != preview:
            return False
        return allowed
    except asyncio.TimeoutError:
        return False
    finally:
        state.approvals.pop(tool["id"], None)


async def direct_command(state: ActiveRunState, executor: ToolExecutor, text: str,
                         params: dict[str, Any], attachments: list[str]) -> str | None:
    command = re.fullmatch(r"/(search|analyze)(?:\s+(.*))?", text.strip(), re.I | re.S)
    if not command:
        return None
    name, value = command[1].lower(), (command[2] or "").strip()
    stage = {"type": "agent_stage", "id": "direct", "agent": "文献检索" if name == "search" else "本地统计"}
    event_bus.upsert_part(state.conversation_id, {**stage, "status": "running", "label": "正在处理"})
    if name == "search":
        years = re.fullmatch(r"(1|3|5|10) years?", str(params.get("years", "")))
        result = await executor.find_papers({
            "query": value,
            "from_year": dt.date.today().year + 1 - int(years[1]) if years else None,
            "sources": params.get("sources"),
        })
        search_event(state, result)
        total = len(result["papers"])
        answer = f"检索到 **{total} 条**去重题录。"
        if total:
            answer += f"\n\n题录与 BibTeX 已保存至 `{result['folder']}/`。检索仅覆盖各来源前 8 条，未核对全文。"
        else:
            answer += "可扩大年份范围或换用英文关键词。"
    else:
        paths = [value] if value else [p for p in attachments if p.lower().endswith((".csv", ".tsv"))]
        if not paths:
            raise ValueError("请先上传 CSV、TSV，或在 /analyze 后填写工作区文件路径。")
        reports = []
        for path in paths:
            reports.append(f"**{path}**\n\n" + await executor.profile_table(path))
            artifact_events(state, executor.created_artifacts)
            checkpoint(state)
        answer = "\n\n".join(reports)
    event_bus.upsert_part(state.conversation_id, {**stage, "status": "done", "label": "已完成"})
    event_bus.upsert_part(state.conversation_id, {"id": "answer", "type": "text", "text": answer})
    artifact_events(state, executor.created_artifacts)
    return answer
