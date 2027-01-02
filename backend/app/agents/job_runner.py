"""SQLite-backed cooperative async background job runner and global Kill Switch.

Guarantees:
1. Every background job is persisted in ``background_jobs`` with explicit lifecycle states:
   ``pending | running | interrupted | done | failed | cancelled``.
2. ``recover_orphaned_jobs()`` marks orphaned ``running`` jobs as ``interrupted`` at startup
   and NEVER automatically replays jobs (preventing duplicate LLM charges or side effects).
3. ``request_cancel_job(job_id)`` sets SQLite cancellation state + in-process cooperative Event.
4. ``kill_all_activity()`` stops all active SSE chat runs (``event_bus.cancel_all_runs()``)
   and cancels every queued or running background job atomically.
"""
from __future__ import annotations

import asyncio
import logging
import time
from typing import Any, Awaitable, Callable

from ..db import pdf_citations_jobs
from ..sse.bus import event_bus

logger = logging.getLogger(__name__)

_LIVE_TASKS: dict[str, asyncio.Task[Any]] = {}
_CANCEL_EVENTS: dict[str, asyncio.Event] = {}


class JobContext:
    """Execution handle passed to a tracked async background job."""

    def __init__(self, job_id: str, cancel_event: asyncio.Event) -> None:
        self.job_id = job_id
        self.cancel_event = cancel_event

    def is_cancelled(self) -> bool:
        if self.cancel_event.is_set():
            return True
        rec = pdf_citations_jobs.get_job_record(self.job_id)
        if not rec:
            return True
        if rec["cancel_requested"] or rec["status"] == "cancelled":
            self.cancel_event.set()
            return True
        return False

    def check_cancelled(self) -> None:
        if self.is_cancelled():
            raise asyncio.CancelledError(f"后台任务 {self.job_id} 已取消。")

    def update_progress(self, progress: float, message: str = "") -> dict[str, Any] | None:
        self.check_cancelled()
        return pdf_citations_jobs.update_job_record(
            self.job_id,
            progress=progress,
            message=message,
            expected_statuses={"running"},
        )


def create_job(
    *,
    project_id: str = "default",
    conversation_id: str = "",
    job_type: str = "generic",
    title: str = "",
    payload: dict[str, Any] | None = None,
    may_incur_llm_cost: bool = False,
) -> dict[str, Any]:
    """Create a persistent pending job record without launching an async runner."""
    return pdf_citations_jobs.create_job_record(
        project_id=project_id,
        conversation_id=conversation_id,
        job_type=job_type,
        title=title,
        payload=payload,
        may_incur_llm_cost=may_incur_llm_cost,
    )


def submit_job(
    *,
    project_id: str = "default",
    conversation_id: str = "",
    job_type: str = "generic",
    title: str = "",
    payload: dict[str, Any] | None = None,
    may_incur_llm_cost: bool = False,
    runner: Callable[[JobContext], Awaitable[dict[str, Any] | Any]],
) -> dict[str, Any]:
    """Persist a new background job and schedule its async runner on the running loop."""
    loop = asyncio.get_running_loop()
    job = create_job(
        project_id=project_id,
        conversation_id=conversation_id,
        job_type=job_type,
        title=title,
        payload=payload,
        may_incur_llm_cost=may_incur_llm_cost,
    )
    job_id = job["id"]
    cancel_ev = asyncio.Event()
    _CANCEL_EVENTS[job_id] = cancel_ev
    ctx = JobContext(job_id, cancel_ev)

    async def _run_tracked() -> None:
        try:
            current = pdf_citations_jobs.get_job_record(job_id)
            if not current or current["cancel_requested"] or current["status"] == "cancelled" or cancel_ev.is_set():
                pdf_citations_jobs.update_job_record(
                    job_id,
                    status="cancelled",
                    message="任务在启动前已取消",
                    finished_at=time.time(),
                    expected_statuses={"pending", "running"},
                )
                return

            pdf_citations_jobs.update_job_record(
                job_id,
                status="running",
                started_at=time.time(),
                message="任务正在执行",
                expected_statuses={"pending"},
            )
            ctx.check_cancelled()
            raw_res = await runner(ctx)
            if ctx.is_cancelled():
                pdf_citations_jobs.update_job_record(
                    job_id,
                    status="cancelled",
                    message="任务已取消",
                    finished_at=time.time(),
                    expected_statuses={"pending", "running"},
                )
                return
            result_dict = raw_res if isinstance(raw_res, dict) else {"output": raw_res}
            pdf_citations_jobs.update_job_record(
                job_id,
                status="done",
                progress=1.0,
                message="任务完成",
                result=result_dict,
                finished_at=time.time(),
                expected_statuses={"running"},
            )
        except asyncio.CancelledError:
            pdf_citations_jobs.update_job_record(
                job_id,
                status="cancelled",
                cancel_requested=True,
                message="任务已取消",
                finished_at=time.time(),
                expected_statuses={"pending", "running"},
            )
        except Exception as exc:
            logger.warning("Background job %s failed: %s", job_id, exc, exc_info=True)
            pdf_citations_jobs.update_job_record(
                job_id,
                status="failed",
                error=f"{type(exc).__name__}: {exc}",
                message="任务执行失败",
                finished_at=time.time(),
                expected_statuses={"pending", "running"},
            )
        finally:
            _LIVE_TASKS.pop(job_id, None)
            _CANCEL_EVENTS.pop(job_id, None)

    task = loop.create_task(_run_tracked(), name=f"probelab_job_{job_id}")
    _LIVE_TASKS[job_id] = task
    return job


def list_jobs(
    *,
    project_id: str | None = None,
    status: str | None = None,
    limit: int = 100,
) -> list[dict[str, Any]]:
    return pdf_citations_jobs.list_job_records(project_id=project_id, status=status, limit=limit)


def get_job(job_id: str) -> dict[str, Any] | None:
    return pdf_citations_jobs.get_job_record(job_id)


def recover_orphaned_jobs(project_id: str | None = None) -> dict[str, Any]:
    """Transition orphaned `running` jobs to `interrupted`; strictly NEVER replay jobs."""
    live_ids = {jid for jid, t in list(_LIVE_TASKS.items()) if not t.done()}
    recovered = pdf_citations_jobs.recover_orphaned_job_records(
        live_job_ids=live_ids,
        project_id=project_id,
    )
    return {
        "recovered_count": len(recovered),
        "replayed_count": 0,
        "recovered_job_ids": [j["id"] for j in recovered],
        "jobs": recovered,
    }


def _cancel_live_task(job_id: str) -> None:
    ev = _CANCEL_EVENTS.get(job_id)
    if ev is not None:
        ev.set()
    task = _LIVE_TASKS.get(job_id)
    if task is not None and not task.done():
        try:
            task_loop = task.get_loop()
            try:
                cur_loop = asyncio.get_running_loop()
            except RuntimeError:
                cur_loop = None
            if cur_loop is task_loop:
                cur_loop.call_soon(task.cancel)
            elif not task_loop.is_closed():
                task_loop.call_soon_threadsafe(task.cancel)
        except RuntimeError as exc:
            logger.debug("Skipping live cancellation for job %s (loop unavailable): %s", job_id, exc)


def request_cancel_job(job_id: str) -> dict[str, Any] | None:
    """Cooperatively cancel a queued or running background job."""
    existing = pdf_citations_jobs.get_job_record(job_id)
    if not existing:
        return None
    if existing["status"] in {"done", "failed", "cancelled", "interrupted"}:
        return {**existing, "already_finished": True}
    _cancel_live_task(job_id)
    updated = pdf_citations_jobs.update_job_record(
        job_id,
        status="cancelled",
        cancel_requested=True,
        message="已请求取消任务",
        finished_at=time.time(),
        expected_statuses={"pending", "running"},
    )
    return updated or existing


def kill_all_activity() -> dict[str, Any]:
    """Global Kill Switch: stop all active SSE runs and cancel all queued/running jobs."""
    cancelled_runs = event_bus.cancel_all_runs()
    cancelled_job_ids = pdf_citations_jobs.cancel_active_job_records()
    for jid in set(cancelled_job_ids) | set(_LIVE_TASKS.keys()) | set(_CANCEL_EVENTS.keys()):
        _cancel_live_task(jid)
    return {
        "ok": True,
        "cancelled_runs": cancelled_runs,
        "cancelled_jobs": len(cancelled_job_ids),
        "cancelled_job_ids": cancelled_job_ids,
    }
