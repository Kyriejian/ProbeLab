"""Batch C: Single-server per-project concurrency limits & atomic dispatch leases.

Shared by Plan Weave (`plan_weave.py`) and Research Board (`orchestrator.py`) so that:
- The same plan block launched simultaneously from Plan Weave and Research Board shares one lease key
  (`plan:<plan_id>:<block_id>`) and can never double-dispatch.
- Per-project parallel limits (default 2) apply independently per project across tabs/boards.
- Stale leases from finished runs or expired reservations are pruned cleanly using an injectable clock.
- Explicitly scoped to local single-server deployment (never spawns background auto-continuation loops).
"""
from __future__ import annotations

import threading
import time
from typing import Any, Callable

from .. import storage
from ..sse.bus import event_bus

DEFAULT_PROJECT_MAX_PARALLEL = 2
DEFAULT_LEASE_TTL_S = 120.0
SINGLE_SERVER_SCOPE_NOTE = (
    "仅作本机单服务实例内的按次并发管控，不自动轮询续跑；"
    "超出同项目并发上限的任务将保留在就绪列表，等待你下一次手动确认运行。"
)

_DISPATCH_LOCK = threading.RLock()
_IN_MEMORY_RESERVATIONS: set[str] = set()
_clock: Callable[[], float] = time.time


class DispatchLimitConflictError(ValueError):
    """Raised when a dispatch conflicts with an existing lease or per-project concurrency limit."""


def set_clock(fn: Callable[[], float] | None) -> None:
    """Test hook for deterministic simulated-time lease verification."""
    global _clock
    _clock = fn or time.time


def now_ts() -> float:
    return float(_clock())


def plan_block_lease_key(plan_id: str, block_id: str) -> str:
    return f"plan:{plan_id}:{block_id}"


def board_card_lease_key(card_id: str) -> str:
    return f"card:{card_id}"


def effective_project_limit(board_max_parallel: int | None = None) -> int:
    if board_max_parallel is None:
        return DEFAULT_PROJECT_MAX_PARALLEL
    return max(1, min(8, int(board_max_parallel)))


def _is_lease_bound_run_active(lease: dict[str, Any], active_runs: dict[str, Any]) -> bool:
    cid = str(lease.get("conversation_id") or "").strip()
    rid = str(lease.get("run_id") or "").strip()
    mid = str(lease.get("assistant_message_id") or "").strip()
    if not cid or not rid:
        return False
    run = active_runs.get(cid)
    if run is None:
        return False
    if str(getattr(run, "run_id", "") or "") != rid:
        return False
    if mid and str(getattr(run, "assistant_message_id", "") or "") != mid:
        return False
    return True


def reconcile_project_leases(project_id: str, *, now: float | None = None) -> list[dict[str, Any]]:
    """Prune leases whose runs finished or whose unheld reservations expired, returning active leases."""
    ts = float(now) if now is not None else now_ts()
    with _DISPATCH_LOCK:
        leases = storage.list_dispatch_leases(project_id)
        active_runs = {r.conversation_id: r for r in event_bus.list_runs()}
        stale_keys: list[str] = []
        live: list[dict[str, Any]] = []
        for lease in leases:
            lk = lease["lease_key"]
            status = str(lease.get("status") or "reserved")
            if status == "reserved":
                if lk in _IN_MEMORY_RESERVATIONS:
                    if lease["expires_at"] > 0 and lease["expires_at"] <= ts:
                        stale_keys.append(lk)
                        _IN_MEMORY_RESERVATIONS.discard(lk)
                    else:
                        live.append(lease)
                else:
                    if lease["expires_at"] <= 0 or lease["expires_at"] <= ts:
                        stale_keys.append(lk)
                    else:
                        live.append(lease)
            else:
                if _is_lease_bound_run_active(lease, active_runs):
                    live.append(lease)
                else:
                    stale_keys.append(lk)
                    _IN_MEMORY_RESERVATIONS.discard(lk)
        if stale_keys:
            storage.delete_dispatch_leases(stale_keys)
        return live


def get_project_concurrency(
    project_id: str,
    *,
    max_parallel: int | None = None,
    now: float | None = None,
) -> dict[str, Any]:
    limit = effective_project_limit(max_parallel)
    live = reconcile_project_leases(project_id, now=now)
    active_count = len(live)
    return {
        "project_id": project_id,
        "max_parallel": limit,
        "active_count": active_count,
        "available_slots": max(0, limit - active_count),
        "active_leases": live,
        "scope_note": SINGLE_SERVER_SCOPE_NOTE,
    }


def is_lease_active(project_id: str, lease_key: str, *, now: float | None = None) -> bool:
    live = reconcile_project_leases(project_id, now=now)
    return any(x["lease_key"] == lease_key for x in live)


def reserve_slot(
    project_id: str,
    lease_key: str,
    *,
    max_parallel: int | None = None,
    board_id: str = "",
    card_id: str = "",
    plan_id: str = "",
    block_id: str = "",
    ttl_s: float = DEFAULT_LEASE_TTL_S,
    now: float | None = None,
) -> dict[str, Any]:
    """Atomically reserve one concurrency slot for a single task within project_id."""
    ts = float(now) if now is not None else now_ts()
    limit = effective_project_limit(max_parallel)
    with _DISPATCH_LOCK:
        live = reconcile_project_leases(project_id, now=ts)
        if any(x["lease_key"] == lease_key for x in live):
            raise DispatchLimitConflictError("该任务已在启动或执行中，请勿重复派发。")
        if len(live) >= limit:
            raise DispatchLimitConflictError(
                f"当前项目并行执行已达上限（{len(live)}/{limit}），请等待运行中的任务结束后再试。"
            )
        lease = storage.upsert_dispatch_lease(
            lease_key=lease_key,
            project_id=project_id,
            board_id=board_id,
            card_id=card_id,
            plan_id=plan_id,
            block_id=block_id,
            status="reserved",
            expires_at=ts + max(5.0, float(ttl_s)),
            now=ts,
        )
        _IN_MEMORY_RESERVATIONS.add(lease_key)
        return lease


def reserve_batch_slots(
    project_id: str,
    candidates: list[dict[str, Any]],
    *,
    max_parallel: int | None = None,
    ttl_s: float = DEFAULT_LEASE_TTL_S,
    now: float | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Atomically reserve up to available_slots unique lease keys for a user-confirmed batch."""
    ts = float(now) if now is not None else now_ts()
    limit = effective_project_limit(max_parallel)
    with _DISPATCH_LOCK:
        live = reconcile_project_leases(project_id, now=ts)
        live_keys = {x["lease_key"] for x in live}
        available = max(0, limit - len(live))

        reserved: list[dict[str, Any]] = []
        deferred: list[dict[str, Any]] = []
        already_active: list[dict[str, Any]] = []
        seen_in_batch: set[str] = set()

        for item in candidates:
            lk = str(item["lease_key"])
            if lk in seen_in_batch or lk in live_keys:
                already_active.append(item)
                continue
            seen_in_batch.add(lk)
            if len(reserved) < available:
                storage.upsert_dispatch_lease(
                    lease_key=lk,
                    project_id=project_id,
                    board_id=str(item.get("board_id") or ""),
                    card_id=str(item.get("card_id") or ""),
                    plan_id=str(item.get("plan_id") or ""),
                    block_id=str(item.get("block_id") or ""),
                    status="reserved",
                    expires_at=ts + max(5.0, float(ttl_s)),
                    now=ts,
                )
                _IN_MEMORY_RESERVATIONS.add(lk)
                live_keys.add(lk)
                reserved.append(item)
            else:
                deferred.append(item)
        return reserved, deferred, already_active


def activate_lease(
    lease_key: str,
    *,
    project_id: str,
    conversation_id: str,
    run_id: str,
    assistant_message_id: str,
    board_id: str = "",
    card_id: str = "",
    plan_id: str = "",
    block_id: str = "",
    now: float | None = None,
) -> bool:
    """Promote a reserved lease to running if its bound run is currently live; otherwise release immediately."""
    ts = float(now) if now is not None else now_ts()
    with _DISPATCH_LOCK:
        _IN_MEMORY_RESERVATIONS.discard(lease_key)
        run = event_bus.get_run(conversation_id) if conversation_id else None
        is_live = (
            run is not None
            and bool(run_id)
            and str(getattr(run, "run_id", "") or "") == str(run_id)
            and (not assistant_message_id or str(getattr(run, "assistant_message_id", "") or "") == str(assistant_message_id))
        )
        if not is_live:
            storage.delete_dispatch_lease(lease_key)
            return False
        storage.upsert_dispatch_lease(
            lease_key=lease_key,
            project_id=project_id,
            board_id=board_id,
            card_id=card_id,
            plan_id=plan_id,
            block_id=block_id,
            conversation_id=conversation_id,
            run_id=run_id,
            assistant_message_id=assistant_message_id,
            status="running",
            expires_at=0.0,
            now=ts,
        )
        return True


def release_lease(lease_key: str) -> None:
    with _DISPATCH_LOCK:
        _IN_MEMORY_RESERVATIONS.discard(lease_key)
        storage.delete_dispatch_lease(lease_key)
