"""Regression tests for Batch A: Plan Weave DAG dependencies, execution sync, and review gating."""
from __future__ import annotations

import asyncio
import uuid
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import storage
from app.agents import plan_weave
from app.main import app
from app.sse.bus import event_bus


def _make_sync_turn_mock(
    *,
    content: str = "本轮实验已完成并生成可核验指标。",
    status: str = "completed",
    error: str = "",
    drop_message: bool = False,
):
    """Return an async mock for plan_weave.execute_conversation_turn persisting a terminal message."""
    calls: list[dict[str, Any]] = []

    async def _mock_turn(
        *,
        conversation_id: str,
        user_text: str,
        mode_params: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        calls.append({"conversation_id": conversation_id, "user_text": user_text, "mode_params": mode_params})
        user_msg = storage.add_message(conversation_id, "user", user_text)
        meta: dict[str, Any] = {"status": status}
        if error:
            meta["error"] = error
        asst_msg = storage.add_message(conversation_id, "assistant", content, metadata=meta)
        msg_id = asst_msg["id"]
        if drop_message:
            with storage.get_conn() as conn:
                conn.execute("DELETE FROM messages WHERE id = ?", (msg_id,))
        return {
            "user_message": user_msg,
            "assistant_message": asst_msg,
            "run_id": f"run_{uuid.uuid4().hex[:8]}",
        }

    return _mock_turn, calls


def test_plan_weave_rejects_review_on_unexecuted_or_unmet_dep_blocks() -> None:
    """Baseline reproduction: pending/ready blocks must never be reviewed or unlock downstream."""
    with TestClient(app) as client:
        proj = client.post("/api/projects", json={"name": "PW Gate Test"}).json()["project"]
        plan = client.post(
            "/api/plans",
            json={"project_id": proj["id"], "title": "DAG 门控测试方案", "goal": "验证依赖与审阅状态机"},
        ).json()["plan"]
        plan_id = plan["id"]
        blk1, blk2, blk3 = plan["blocks"][0], plan["blocks"][1], plan["blocks"][2]
        assert blk1["status"] == "ready"
        assert blk2["status"] == "pending"
        assert blk3["status"] == "pending"

        # Baseline bug: directly passing pending blk_2 previously succeeded and unlocked blk_3
        r_blk2_pass = client.post(f"/api/plans/{plan_id}/blocks/{blk2['id']}/review", json={"passed": True, "notes": "越权通过"})
        assert r_blk2_pass.status_code in {400, 409}

        r_blk2_fail = client.post(f"/api/plans/{plan_id}/blocks/{blk2['id']}/review", json={"passed": False, "notes": "越权打回"})
        assert r_blk2_fail.status_code in {400, 409}

        # Ready but unexecuted blk_1 also cannot be reviewed
        r_blk1_pass = client.post(f"/api/plans/{plan_id}/blocks/{blk1['id']}/review", json={"passed": True, "notes": "未执行通过"})
        assert r_blk1_pass.status_code in {400, 409}
        r_blk1_fail = client.post(f"/api/plans/{plan_id}/blocks/{blk1['id']}/review", json={"passed": False, "notes": "未执行打回"})
        assert r_blk1_fail.status_code in {400, 409}

        # Verify zero side effects on statuses and review_cycles
        refreshed = client.get(f"/api/plans/{plan_id}").json()["plan"]
        assert [b["status"] for b in refreshed["blocks"]] == ["ready", "pending", "pending"]
        assert [b["review_cycles"] for b in refreshed["blocks"]] == [0, 0, 0]
        assert refreshed["blocks"][0]["can_execute"] is True
        assert refreshed["blocks"][0]["can_review"] is False
        assert refreshed["blocks"][0]["review_disabled_reason"]
        assert refreshed["blocks"][1]["can_execute"] is False
        assert refreshed["blocks"][1]["execute_disabled_reason"]


def test_plan_weave_unknown_dependency_rejected_before_write() -> None:
    """Unknown dependencies must be rejected with 400 before mutating persisted plan blocks."""
    with TestClient(app) as client:
        proj = client.post("/api/projects", json={"name": "PW Unknown Dep"}).json()["project"]

        # Creating a plan with unknown dependency must fail before write
        bad_create = client.post(
            "/api/plans",
            json={
                "project_id": proj["id"],
                "title": "非法依赖方案",
                "blocks": [
                    {"id": "b1", "title": "孤立块", "depends_on": ["ghost_block"]},
                ],
            },
        )
        assert bad_create.status_code == 400
        assert client.get(f"/api/plans?project_id={proj['id']}").json()["plans"] == []

        plan = client.post("/api/plans", json={"project_id": proj["id"], "title": "正常方案"}).json()["plan"]
        plan_id = plan["id"]
        orig_count = len(plan["blocks"])

        # Adding a block with unknown dep must fail and not persist
        bad_add = client.post(
            f"/api/plans/{plan_id}/blocks",
            json={"title": "坏依赖块", "depends_on": ["does_not_exist"]},
        )
        assert bad_add.status_code == 400
        after_add = client.get(f"/api/plans/{plan_id}").json()["plan"]
        assert len(after_add["blocks"]) == orig_count

        # Patching blocks with self-dependency or unknown dependency must fail before write
        bad_patch = client.patch(
            f"/api/plans/{plan_id}",
            json={"blocks": [{"id": "b1", "title": "自环块", "depends_on": ["b1"]}]},
        )
        assert bad_patch.status_code == 400
        after_patch = client.get(f"/api/plans/{plan_id}").json()["plan"]
        assert len(after_patch["blocks"]) == orig_count

        # Historical plan with corrupted unknown dependency in DB stays readable but cannot execute/review
        corrupted = [dict(b) for b in after_patch["blocks"]]
        corrupted[0]["depends_on"] = ["missing_hist_dep"]
        storage.update_research_plan(plan_id, blocks=corrupted)

        hist_get = client.get(f"/api/plans/{plan_id}")
        assert hist_get.status_code == 200
        b0 = hist_get.json()["plan"]["blocks"][0]
        assert b0["deps_satisfied"] is False
        assert b0["can_execute"] is False
        assert b0["can_review"] is False
        assert client.post(f"/api/plans/{plan_id}/blocks/{b0['id']}/execute", json={}).status_code == 400
        assert client.post(f"/api/plans/{plan_id}/blocks/{b0['id']}/review", json={"passed": True}).status_code in {400, 409}


def test_plan_weave_prevents_duplicate_start_and_review_while_running(monkeypatch: pytest.MonkeyPatch) -> None:
    """Running block cannot be started again or reviewed until its run finishes with completed status."""
    started: list[tuple[str, str]] = []

    async def _live_turn(*, conversation_id: str, user_text: str, **kwargs: Any) -> dict[str, Any]:
        user_msg = storage.add_message(conversation_id, "user", user_text)
        asst_msg = storage.add_message(conversation_id, "assistant", "", metadata={"status": "running"})
        run_id = f"live_{uuid.uuid4().hex[:6]}"
        event_bus.start_run(conversation_id, run_id, asst_msg["id"])
        started.append((conversation_id, asst_msg["id"]))
        return {"user_message": user_msg, "assistant_message": asst_msg, "run_id": run_id}

    monkeypatch.setattr(plan_weave, "execute_conversation_turn", _live_turn)

    with TestClient(app) as client:
        proj = client.post("/api/projects", json={"name": "PW Running Test"}).json()["project"]
        plan = client.post("/api/plans", json={"project_id": proj["id"], "title": "运行中互斥方案"}).json()["plan"]
        plan_id = plan["id"]
        blk1_id = plan["blocks"][0]["id"]

        try:
            r1 = client.post(f"/api/plans/{plan_id}/blocks/{blk1_id}/execute", json={})
            assert r1.status_code == 200
            b1 = r1.json()["plan"]["blocks"][0]
            assert b1["status"] == "running"
            assert b1["running"] is True
            assert b1["can_execute"] is False
            assert b1["can_review"] is False
            assert len(started) == 1

            # Duplicate start must be blocked with 409 and must not invoke runtime again
            dup = client.post(f"/api/plans/{plan_id}/blocks/{blk1_id}/execute", json={})
            assert dup.status_code == 409
            assert len(started) == 1

            # Review while running must be blocked with 409
            rev = client.post(f"/api/plans/{plan_id}/blocks/{blk1_id}/review", json={"passed": True})
            assert rev.status_code == 409

            # Complete the active run with persisted completed assistant message
            cid, mid = started[0]
            saved = storage.update_message(mid, content="已完成本轮对照基线脚手架构建。", metadata={"status": "completed"})
            event_bus.finish_run(cid, status="completed", message=saved)

            synced = client.get(f"/api/plans/{plan_id}").json()["plan"]
            assert synced["blocks"][0]["status"] == "in_review"
            assert synced["blocks"][0]["can_review"] is True
            assert synced["blocks"][0]["can_execute"] is False
            assert "对照基线脚手架" in synced["blocks"][0]["result_summary"]
        finally:
            for cid, _ in started:
                if event_bus.get_run(cid):
                    event_bus.finish_run(cid, status="stopped")


def test_plan_weave_failed_stopped_missing_and_launch_error_never_reuse_old_reply(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Launch errors, invalid runs, error/stopped replies, and missing records restore retryable state and never reuse old replies."""
    with TestClient(app) as client:
        proj = client.post("/api/projects", json={"name": "PW Recovery Test"}).json()["project"]
        plan = client.post("/api/plans", json={"project_id": proj["id"], "title": "异常恢复测试方案"}).json()["plan"]
        plan_id = plan["id"]
        blk1_id = plan["blocks"][0]["id"]
        blk2_id = plan["blocks"][1]["id"]

        # 1. Startup exception -> recovers to ready (never stuck running or in_review)
        async def _boom(**kwargs: Any) -> dict[str, Any]:
            raise RuntimeError("simulated runtime launch failure")

        monkeypatch.setattr(plan_weave, "execute_conversation_turn", _boom)
        with pytest.raises(RuntimeError, match="simulated runtime launch failure"):
            client.post(f"/api/plans/{plan_id}/blocks/{blk1_id}/execute", json={})
        after_boom = client.get(f"/api/plans/{plan_id}").json()["plan"]
        assert after_boom["blocks"][0]["status"] == "ready"
        assert after_boom["blocks"][0]["last_run_status"] == "launch_failed"
        assert after_boom["blocks"][1]["status"] == "pending"

        # 2. Invalid/empty run return (no assistant_message.id / no run_id) -> 400 and recovers to ready
        async def _empty_run(**kwargs: Any) -> dict[str, Any]:
            return {"user_message": None, "assistant_message": None, "run_id": None}

        monkeypatch.setattr(plan_weave, "execute_conversation_turn", _empty_run)
        r_empty = client.post(f"/api/plans/{plan_id}/blocks/{blk1_id}/execute", json={})
        assert r_empty.status_code == 400
        after_empty = client.get(f"/api/plans/{plan_id}").json()["plan"]
        assert after_empty["blocks"][0]["status"] == "ready"

        # 3. Latest reply ended in error / stopped / needs_api_key -> recovers to ready, never enters in_review
        for bad_status in ("error", "stopped", "needs_api_key"):
            mock_bad, _ = _make_sync_turn_mock(content="失败或中断输出", status=bad_status, error=bad_status)
            monkeypatch.setattr(plan_weave, "execute_conversation_turn", mock_bad)
            r_bad = client.post(f"/api/plans/{plan_id}/blocks/{blk1_id}/execute", json={})
            assert r_bad.status_code == 200
            b0 = r_bad.json()["plan"]["blocks"][0]
            assert b0["status"] == "ready"
            assert b0["can_review"] is False
            assert client.post(f"/api/plans/{plan_id}/blocks/{blk1_id}/review", json={"passed": True}).status_code == 409

        # 4. First run succeeds -> review rejects -> rework; then rework run fails/stops/drops record -> MUST NOT reuse first run's reply!
        mock_ok1, _ = _make_sync_turn_mock(content="FIRST_RUN_SUCCESS_EVIDENCE_ONLY", status="completed")
        monkeypatch.setattr(plan_weave, "execute_conversation_turn", mock_ok1)
        r_ok1 = client.post(f"/api/plans/{plan_id}/blocks/{blk1_id}/execute", json={})
        assert r_ok1.status_code == 200
        assert r_ok1.json()["plan"]["blocks"][0]["status"] == "in_review"
        assert "FIRST_RUN_SUCCESS_EVIDENCE_ONLY" in r_ok1.json()["plan"]["blocks"][0]["result_summary"]

        r_rej = client.post(f"/api/plans/{plan_id}/blocks/{blk1_id}/review", json={"passed": False, "notes": "补充消融指标"})
        assert r_rej.status_code == 200
        assert r_rej.json()["plan"]["blocks"][0]["status"] == "rework"
        assert r_rej.json()["plan"]["blocks"][0]["review_cycles"] == 1

        # Un-rerun rework block cannot be reviewed
        assert client.post(f"/api/plans/{plan_id}/blocks/{blk1_id}/review", json={"passed": True}).status_code == 409

        # Rework rerun fails with stopped / error / missing message -> stays rework, old summary cleared, cannot review
        for bad_status, drop_msg in (("stopped", False), ("error", False), ("completed", True)):
            mock_fail2, _ = _make_sync_turn_mock(
                content="BAD_REWORK_TEXT", status=bad_status, error="fail", drop_message=drop_msg
            )
            monkeypatch.setattr(plan_weave, "execute_conversation_turn", mock_fail2)
            r_f2 = client.post(f"/api/plans/{plan_id}/blocks/{blk1_id}/execute", json={})
            assert r_f2.status_code == 200
            b0 = r_f2.json()["plan"]["blocks"][0]
            assert b0["status"] == "rework"
            assert "FIRST_RUN_SUCCESS_EVIDENCE_ONLY" not in (b0.get("result_summary") or "")
            assert b0["can_review"] is False
            assert client.post(f"/api/plans/{plan_id}/blocks/{blk1_id}/review", json={"passed": True}).status_code == 409
            assert r_f2.json()["plan"]["blocks"][1]["id"] == blk2_id
            assert r_f2.json()["plan"]["blocks"][1]["status"] == "pending"


def test_plan_weave_rework_rerun_pass_exhausted_blocked_and_passed_repeat_no_side_effects(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify full rework->rerun->pass unlocking, max_review_cycles exhaustion->blocked, and repeat clicks on passed."""
    with TestClient(app) as client:
        proj = client.post("/api/projects", json={"name": "PW Lifecycle Test"}).json()["project"]
        plan = client.post("/api/plans", json={"project_id": proj["id"], "title": "完整生命周期方案"}).json()["plan"]
        plan_id = plan["id"]
        blk1_id = plan["blocks"][0]["id"]
        blk2_id = plan["blocks"][1]["id"]
        blk3_id = plan["blocks"][2]["id"]

        # blk1: run -> reject (rework 1/2) -> rerun -> pass -> unlocks blk2
        mock_1, calls_1 = _make_sync_turn_mock(content="块 1 初次输出", status="completed")
        monkeypatch.setattr(plan_weave, "execute_conversation_turn", mock_1)
        assert client.post(f"/api/plans/{plan_id}/blocks/{blk1_id}/execute", json={}).json()["plan"]["blocks"][0]["status"] == "in_review"
        r1_fail = client.post(f"/api/plans/{plan_id}/blocks/{blk1_id}/review", json={"passed": False, "notes": "需补充细节"})
        assert r1_fail.status_code == 200 and r1_fail.json()["plan"]["blocks"][0]["status"] == "rework"

        mock_1b, calls_1b = _make_sync_turn_mock(content="块 1 返工修订输出", status="completed")
        monkeypatch.setattr(plan_weave, "execute_conversation_turn", mock_1b)
        r1_rerun = client.post(f"/api/plans/{plan_id}/blocks/{blk1_id}/execute", json={})
        assert r1_rerun.status_code == 200 and r1_rerun.json()["plan"]["blocks"][0]["status"] == "in_review"
        assert "返工修订输出" in r1_rerun.json()["plan"]["blocks"][0]["result_summary"]

        r1_pass = client.post(f"/api/plans/{plan_id}/blocks/{blk1_id}/review", json={"passed": True, "notes": "最终通过"})
        assert r1_pass.status_code == 200
        assert r1_pass.json()["plan"]["blocks"][0]["status"] == "passed"
        assert r1_pass.json()["plan"]["blocks"][1]["status"] == "ready"
        assert r1_pass.json()["plan"]["blocks"][2]["status"] == "pending"

        # Repeat clicks on passed blk1 (pass, fail, execute) must return 409 with zero side effects
        assert client.post(f"/api/plans/{plan_id}/blocks/{blk1_id}/review", json={"passed": True, "notes": "重复通过"}).status_code == 409
        assert client.post(f"/api/plans/{plan_id}/blocks/{blk1_id}/review", json={"passed": False, "notes": "试图反悔"}).status_code == 409
        assert client.post(f"/api/plans/{plan_id}/blocks/{blk1_id}/execute", json={}).status_code == 409
        assert len(calls_1) == 1 and len(calls_1b) == 1
        snap = client.get(f"/api/plans/{plan_id}").json()["plan"]
        assert snap["blocks"][0]["status"] == "passed"
        assert snap["blocks"][0]["review_cycles"] == 1
        assert snap["blocks"][0]["review_notes"] == "最终通过"

        # blk2: exhaust max_review_cycles=2 -> blocked; cannot execute or review further; blk3 stays pending
        mock_2, calls_2 = _make_sync_turn_mock(content="块 2 实验输出", status="completed")
        monkeypatch.setattr(plan_weave, "execute_conversation_turn", mock_2)
        assert client.post(f"/api/plans/{plan_id}/blocks/{blk2_id}/execute", json={}).json()["plan"]["blocks"][1]["status"] == "in_review"
        r2_f1 = client.post(f"/api/plans/{plan_id}/blocks/{blk2_id}/review", json={"passed": False, "notes": "第 1 次打回"})
        assert r2_f1.status_code == 200 and r2_f1.json()["plan"]["blocks"][1]["status"] == "rework"

        assert client.post(f"/api/plans/{plan_id}/blocks/{blk2_id}/execute", json={}).json()["plan"]["blocks"][1]["status"] == "in_review"
        r2_f2 = client.post(f"/api/plans/{plan_id}/blocks/{blk2_id}/review", json={"passed": False, "notes": "第 2 次打回封锁"})
        assert r2_f2.status_code == 200
        assert r2_f2.json()["plan"]["blocks"][1]["status"] == "blocked"
        assert r2_f2.json()["plan"]["blocks"][1]["review_cycles"] == 2
        assert r2_f2.json()["plan"]["blocks"][2]["id"] == blk3_id
        assert r2_f2.json()["plan"]["blocks"][2]["status"] == "pending"

        # Blocked block cannot execute or review
        assert client.post(f"/api/plans/{plan_id}/blocks/{blk2_id}/execute", json={}).status_code == 409
        assert client.post(f"/api/plans/{plan_id}/blocks/{blk2_id}/review", json={"passed": True}).status_code == 409
        assert client.post(f"/api/plans/{plan_id}/blocks/{blk2_id}/review", json={"passed": False}).status_code == 409
        assert len(calls_2) == 2
        final_snap = client.get(f"/api/plans/{plan_id}").json()["plan"]
        assert final_snap["blocks"][1]["status"] == "blocked"
        assert final_snap["blocks"][1]["review_cycles"] == 2
        assert final_snap["blocks"][2]["status"] == "pending"


def test_plan_weave_concurrent_execute_independent_blocks_preserves_both_and_protects_launching(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Concurrent execute on independent blk_1 (0.18s) and blk_4 (0.01s) must not clobber blk_4 or prematurely recover launching blk_1."""
    active_count = 0
    max_concurrent = 0
    mid_get_snapshots: list[dict[str, Any]] = []

    with TestClient(app) as client:
        proj = client.post("/api/projects", json={"name": "PW Concurrent Test"}).json()["project"]
        plan = client.post("/api/plans", json={"project_id": proj["id"], "title": "并发块测试方案"}).json()["plan"]
        plan_id = plan["id"]
        blk1_id = plan["blocks"][0]["id"]

        add_r = client.post(
            f"/api/plans/{plan_id}/blocks",
            json={"title": "独立并行块 4", "brief": "无前置依赖", "depends_on": []},
        )
        assert add_r.status_code == 200
        blk4_id = add_r.json()["block"]["id"]

        completion_order: list[str] = []
        both_entered = asyncio.Event()
        blk4_finished = asyncio.Event()

        async def _delayed_turn(*, conversation_id: str, user_text: str, **kwargs: Any) -> dict[str, Any]:
            nonlocal active_count, max_concurrent
            is_blk4 = "独立并行块 4" in user_text
            active_count += 1
            max_concurrent = max(max_concurrent, active_count)
            if active_count >= 2:
                both_entered.set()
            try:
                # Deterministic event sync proves true concurrency without wall-clock sleep flakiness
                await asyncio.wait_for(both_entered.wait(), timeout=5.0)
                if is_blk4:
                    # Mid-flight GET while blk_1 is guaranteed still running must not recover blk_1 to ready
                    mid_get_snapshots.append(plan_weave.get_plan_synced(plan_id))
                    u_msg = storage.add_message(conversation_id, "user", user_text)
                    a_msg = storage.add_message(conversation_id, "assistant", "BLK4_CONCURRENT_OK", metadata={"status": "completed"})
                    completion_order.append("blk4")
                    blk4_finished.set()
                else:
                    await asyncio.wait_for(blk4_finished.wait(), timeout=5.0)
                    u_msg = storage.add_message(conversation_id, "user", user_text)
                    a_msg = storage.add_message(conversation_id, "assistant", "BLK1_CONCURRENT_OK", metadata={"status": "completed"})
                    completion_order.append("blk1")
                return {"user_message": u_msg, "assistant_message": a_msg, "run_id": f"conc_{uuid.uuid4().hex[:8]}"}
            finally:
                active_count -= 1

        monkeypatch.setattr(plan_weave, "execute_conversation_turn", _delayed_turn)

        async def _run_both():
            res1, res4 = await asyncio.gather(
                plan_weave.execute_plan_block(plan_id, blk1_id),
                plan_weave.execute_plan_block(plan_id, blk4_id),
            )
            return res1, res4

        res1, res4 = asyncio.run(_run_both())
        assert res1["run_id"] and res4["run_id"]
        assert max_concurrent == 2, f"Expected independent blocks to run concurrently, got max_concurrent={max_concurrent}"
        assert completion_order == ["blk4", "blk1"]

        # During blk_1 launch, mid-flight GET must have seen blk_1 still running (not prematurely recovered to ready)
        assert mid_get_snapshots
        mid_blk1 = next(b for b in mid_get_snapshots[0]["blocks"] if b["id"] == blk1_id)
        assert mid_blk1["status"] == "running"
        assert mid_blk1["running"] is True

        # Final persisted state must keep BOTH blk_1 and blk_4 in_review with their own summaries
        final_plan = client.get(f"/api/plans/{plan_id}").json()["plan"]
        by_id = {b["id"]: b for b in final_plan["blocks"]}
        assert by_id[blk1_id]["status"] == "in_review"
        assert "BLK1_CONCURRENT_OK" in by_id[blk1_id]["result_summary"]
        assert by_id[blk4_id]["status"] == "in_review"
        assert "BLK4_CONCURRENT_OK" in by_id[blk4_id]["result_summary"]


def test_plan_weave_unrelated_chat_run_cannot_replace_in_review_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """An ordinary chat run in an in_review block's conversation must never hijack status or overwrite result_summary."""
    mock_ok, _ = _make_sync_turn_mock(content="ORIGINAL_BLOCK_EVIDENCE_KEEP", status="completed")
    monkeypatch.setattr(plan_weave, "execute_conversation_turn", mock_ok)

    with TestClient(app) as client:
        proj = client.post("/api/projects", json={"name": "PW Chat Isolation"}).json()["project"]
        plan = client.post("/api/plans", json={"project_id": proj["id"], "title": "普通聊天隔离方案"}).json()["plan"]
        plan_id = plan["id"]
        blk1_id = plan["blocks"][0]["id"]

        ex = client.post(f"/api/plans/{plan_id}/blocks/{blk1_id}/execute", json={})
        assert ex.status_code == 200
        cid = ex.json()["conversation_id"]
        assert ex.json()["plan"]["blocks"][0]["status"] == "in_review"
        assert "ORIGINAL_BLOCK_EVIDENCE_KEEP" in ex.json()["plan"]["blocks"][0]["result_summary"]

        # Simulate an unrelated ordinary chat starting on the same conversation with a different run_id & message_id
        other_msg = storage.add_message(cid, "assistant", "", metadata={"status": "running"})
        event_bus.start_run(cid, "unrelated_chat_run", other_msg["id"])
        try:
            during_chat = client.get(f"/api/plans/{plan_id}").json()["plan"]["blocks"][0]
            assert during_chat["status"] == "in_review"
            assert during_chat["running"] is False
            assert "ORIGINAL_BLOCK_EVIDENCE_KEEP" in during_chat["result_summary"]

            saved_chat = storage.update_message(
                other_msg["id"],
                content="UNRELATED_CHAT_SHOULD_NOT_OVERWRITE",
                metadata={"status": "completed"},
            )
            event_bus.finish_run(cid, status="completed", message=saved_chat)
        finally:
            if event_bus.get_run(cid):
                event_bus.finish_run(cid, status="stopped")

        after_chat = client.get(f"/api/plans/{plan_id}").json()["plan"]["blocks"][0]
        assert after_chat["status"] == "in_review"
        assert "ORIGINAL_BLOCK_EVIDENCE_KEEP" in after_chat["result_summary"]
        assert "UNRELATED_CHAT_SHOULD_NOT_OVERWRITE" not in after_chat["result_summary"]

        # Block remains cleanly reviewable and unlocks blk_2
        r_pass = client.post(f"/api/plans/{plan_id}/blocks/{blk1_id}/review", json={"passed": True, "notes": "原证据通过"})
        assert r_pass.status_code == 200
        assert r_pass.json()["plan"]["blocks"][0]["status"] == "passed"
        assert r_pass.json()["plan"]["blocks"][1]["status"] == "ready"
