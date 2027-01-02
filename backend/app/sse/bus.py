"""In-memory async SSE event bus with live snapshot and cooperative run cancellation."""
from __future__ import annotations

import asyncio
from copy import deepcopy
import json
import logging
import time
from dataclasses import dataclass, field
from typing import Any, AsyncIterator

logger = logging.getLogger(__name__)


@dataclass
class ActiveRunState:
    run_id: str
    conversation_id: str
    assistant_message_id: str
    started_at: float = field(default_factory=time.time)
    parts: list[dict[str, Any]] = field(default_factory=list)
    cancel_event: asyncio.Event = field(default_factory=asyncio.Event)
    status: str = "running"
    task: asyncio.Task | None = None
    approvals: dict[str, asyncio.Future[bool]] = field(default_factory=dict)
    steer_notes: list[str] = field(default_factory=list)
    runtime_kind: str = "native"
    agent_label: str = ""
    model: str = ""
    progress: dict[str, Any] = field(default_factory=dict)
    previous_elapsed: float = 0
    citations: list[dict[str, Any]] = field(default_factory=list)


class EventBus:
    QUEUE_MAXSIZE = 2000

    def __init__(self) -> None:
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = {}
        self._runs: dict[str, ActiveRunState] = {}

    def start_run(self, conversation_id: str, run_id: str, assistant_message_id: str) -> ActiveRunState:
        state = ActiveRunState(
            run_id=run_id,
            conversation_id=conversation_id,
            assistant_message_id=assistant_message_id,
        )
        self._runs[conversation_id] = state
        self.publish(
            conversation_id,
            {
                "t": "run-started",
                "conversationId": conversation_id,
                "runId": run_id,
                "messageId": assistant_message_id,
                "ts": state.started_at,
            },
        )
        return state

    def get_run(self, conversation_id: str) -> ActiveRunState | None:
        return self._runs.get(conversation_id)

    def list_runs(self) -> list[ActiveRunState]:
        return list(self._runs.values())

    def pending_approvals(self, conversation_id: str) -> list[dict[str, Any]]:
        state = self._runs.get(conversation_id)
        if not state:
            return []
        out: list[dict[str, Any]] = []
        parts_by_id = {str(p.get("id")): p for p in state.parts if p.get("id")}
        for pid, fut in list(state.approvals.items()):
            if fut.done():
                continue
            part = parts_by_id.get(pid) or {}
            inp = part.get("input") if isinstance(part.get("input"), dict) else {}
            cmd = str(inp.get("command") or inp.get("script_path") or inp.get("code") or "")[:160]
            out.append(
                {
                    "part_id": pid,
                    "tool": str(part.get("name") or "command"),
                    "command": cmd,
                    "label": str(part.get("label") or part.get("name") or "待审批操作"),
                }
            )
        return out

    def add_steer(self, conversation_id: str, text: str) -> bool:
        state = self._runs.get(conversation_id)
        cleaned = (text or "").strip()
        if not state or not cleaned:
            return False
        state.steer_notes.append(cleaned[:1200])
        self.upsert_part(
            conversation_id,
            {
                "id": f"steer_{len(state.steer_notes)}_{int(time.time() * 1000) % 100000}",
                "type": "reasoning",
                "text": f"【用户实时纠偏 Steer】{cleaned[:360]}",
            },
        )
        return True

    def drain_steers(self, conversation_id: str) -> list[str]:
        state = self._runs.get(conversation_id)
        if not state or not state.steer_notes:
            return []
        notes = list(state.steer_notes)
        state.steer_notes.clear()
        return notes

    def cancel_run(self, conversation_id: str) -> bool:
        state = self._runs.get(conversation_id)
        if not state:
            return False
        if not state.cancel_event.is_set():
            state.cancel_event.set()
            if state.task and not state.task.done():
                try:
                    task_loop = state.task.get_loop()
                    try:
                        running_loop = asyncio.get_running_loop()
                    except RuntimeError:
                        running_loop = None
                    if running_loop is task_loop:
                        running_loop.call_soon(state.task.cancel)
                    elif not task_loop.is_closed():
                        task_loop.call_soon_threadsafe(state.task.cancel)
                except RuntimeError as exc:
                    logger.debug("Skipping SSE task cancel scheduling for %s: %s", conversation_id, exc)
        return True

    def cancel_all_runs(self) -> int:
        """Signal cooperative cancellation on every active SSE run; returns count signalled."""
        cancelled = 0
        for cid in list(self._runs.keys()):
            if self.cancel_run(cid):
                cancelled += 1
        return cancelled

    def upsert_part(self, conversation_id: str, part: dict[str, Any]) -> None:
        state = self._runs.get(conversation_id)
        if state:
            pid = part.get("id")
            replaced = False
            if pid:
                for idx, existing in enumerate(state.parts):
                    if existing.get("id") == pid:
                        state.parts[idx] = part
                        replaced = True
                        break
            if not replaced:
                state.parts.append(part)
        self.publish(
            conversation_id,
            {
                "t": "part",
                "conversationId": conversation_id,
                "runId": state.run_id if state else "",
                "messageId": state.assistant_message_id if state else "",
                "part": deepcopy(part),
                "ts": time.time(),
            },
        )

    def emit_part_delta(
        self,
        conversation_id: str,
        part_id: str,
        field: str,
        delta: str,
        *,
        part_type: str | None = None,
        stage: str | None = None,
    ) -> None:
        """Emit an incremental `part_delta` event while keeping ActiveRunState.parts snapshot in sync."""
        if not delta or field not in {"text", "reasoning"}:
            return
        state = self._runs.get(conversation_id)
        if state:
            resolved_type = part_type or ("reasoning" if field == "reasoning" else "text")
            existing_part: dict[str, Any] | None = None
            for existing in state.parts:
                if existing.get("id") == part_id:
                    existing_part = existing
                    break
            if existing_part is None:
                new_part: dict[str, Any] = {"id": part_id, "type": resolved_type, "text": delta}
                if stage:
                    new_part["stage"] = stage
                state.parts.append(new_part)
            else:
                existing_part["text"] = str(existing_part.get("text") or "") + delta
        self.publish(
            conversation_id,
            {
                "t": "part_delta",
                "conversationId": conversation_id,
                "runId": state.run_id if state else "",
                "messageId": state.assistant_message_id if state else "",
                "part_id": part_id,
                "field": field,
                "delta": delta,
                "ts": time.time(),
            },
        )

    def finish_run(
        self,
        conversation_id: str,
        status: str,
        message: dict[str, Any] | None = None,
        error: str | None = None,
    ) -> None:
        state = self._runs.pop(conversation_id, None)
        self.publish(
            conversation_id,
            {
                "t": "done",
                "conversationId": conversation_id,
                "runId": state.run_id if state else "",
                "status": status,
                "message": message,
                "error": error,
                "ts": time.time(),
            },
        )

    def publish(self, conversation_id: str, frame: dict[str, Any]) -> None:
        for q in list(self._subscribers.get(conversation_id, set())):
            try:
                q.put_nowait(frame)
            except asyncio.QueueFull:
                # A reconnect will receive the current snapshot, even if "done" overflowed.
                while not q.empty():
                    q.get_nowait()
                q.put_nowait({"t": "reconnect"})

    async def subscribe(self, conversation_id: str) -> AsyncIterator[str]:
        q: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=self.QUEUE_MAXSIZE)
        self._subscribers.setdefault(conversation_id, set()).add(q)
        try:
            active = self._runs.get(conversation_id)
            snapshot = {
                "t": "snapshot",
                "conversationId": conversation_id,
                "running": active is not None,
                "runId": active.run_id if active else None,
                "messageId": active.assistant_message_id if active else None,
                "parts": list(active.parts) if active else [],
                "ts": time.time(),
            }
            yield f"data: {json.dumps(snapshot, ensure_ascii=False)}\n\n"
            while True:
                try:
                    frame = await asyncio.wait_for(q.get(), timeout=15.0)
                    if frame["t"] == "reconnect":
                        return
                    yield f"data: {json.dumps(frame, ensure_ascii=False)}\n\n"
                except asyncio.TimeoutError:
                    yield ": keepalive\n\n"
        finally:
            subs = self._subscribers.get(conversation_id)
            if subs:
                subs.discard(q)
                if not subs:
                    self._subscribers.pop(conversation_id, None)


event_bus = EventBus()
