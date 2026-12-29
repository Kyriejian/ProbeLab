"""Batch C regression tests: Plan-to-Board linkage, idempotent export, shared atomic gates,
independent card run binding, project concurrency limits & leases, run-ready confirmation,
restart recovery, unrelated chat protection, and legacy SQLite migration.
"""
from __future__ import annotations

import asyncio
import sqlite3
import time
import uuid
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import storage
from app.agents import orchestrator, plan_weave
from app.main import app
from app.sse.bus import event_bus


def _create_project(client: TestClient, name: str) -> dict[str, Any]:
    resp = client.post("/api/projects", json={"name": name})
    assert resp.status_code == 200
    return resp.json()["project"]


def _make_turn_simulator(
    outcomes: list[dict[str, Any]],
    *,
    recorded: list[dict[str, Any]] | None = None,
):
    idx_box = {"i": 0}

    async def _sim_turn(
        *,
        conversation_id: str,
        user_text: str,
        mode_params: dict[str, Any] | None = None,
        **kwargs: Any,
    ) -> dict[str, Any]:
        i = idx_box["i"]
        idx_box["i"] += 1
        spec = outcomes[min(i, len(outcomes) - 1)]
        if recorded is not None:
            recorded.append({"conversation_id": conversation_id, "user_text": user_text, "spec": spec})
        if spec.get("delay_s"):
            await asyncio.sleep(float(spec["delay_s"]))
        if spec.get("raise_exc"):
            raise spec["raise_exc"]

        user_msg = storage.add_message(conversation_id, "user", user_text)
        run_id = f"simc_{uuid.uuid4().hex[:8]}"
        if spec.get("omit_assistant_message"):
            return {
                "user_message": user_msg,
                "assistant_message": {"id": f"missing_{uuid.uuid4().hex[:6]}"},
                "run_id": run_id,
            }
        asst_msg = storage.add_message(
            conversation_id,
            "assistant",
            str(spec.get("content") or ""),
            metadata={"status": str(spec.get("status") or "completed"), "error": str(spec.get("error") or "")},
        )
        if spec.get("keep_running_on_bus"):
            event_bus.start_run(conversation_id, run_id, asst_msg["id"])
        return {"user_message": user_msg, "assistant_message": asst_msg, "run_id": run_id}

    return _sim_turn


def test_plan_export_idempotent_linkage_bidirectional_sync_and_anti_bypass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Re-exporting the same plan version must not duplicate cards; linked cards must enforce
    Plan Weave dependency/review gates, block PATCH/send bypasses, and stay synced both ways."""
    with TestClient(app) as client:
        proj = _create_project(client, f"BatchC Link {uuid.uuid4().hex[:6]}")
        pid = proj["id"]

        plan = client.post("/api/plans", json={"project_id": pid, "title": "等变催化验证方案", "goal": "复算五折误差"}).json()["plan"]
        plan_id = plan["id"]
        blk1_id = plan["blocks"][0]["id"]
        blk2_id = plan["blocks"][1]["id"]

        # 1. Export twice -> same board, same 3 cards, ZERO duplicates, full metadata preserved
        exp1 = client.post(f"/api/plans/{plan_id}/export-board")
        assert exp1.status_code == 200
        b1 = exp1.json()["board"]
        assert len(b1["cards"]) == 3

        exp2 = client.post(f"/api/plans/{plan_id}/export-board")
        assert exp2.status_code == 200
        b2 = exp2.json()["board"]
        assert b2["id"] == b1["id"]
        assert len(b2["cards"]) == 3
        assert [c["id"] for c in b2["cards"]] == [c["id"] for c in b1["cards"]]

        c1 = next(c for c in b2["cards"] if c["plan_block_id"] == blk1_id)
        c2 = next(c for c in b2["cards"] if c["plan_block_id"] == blk2_id)
        assert c1["source_kind"] == "plan_block"
        assert c1["plan_id"] == plan_id
        assert c1["plan_version"] == plan["version"]
        assert c1["requires_review"] is True
        assert c2["depends_on"] == [blk1_id]
        assert c2["depends_on_items"][0]["title"] == plan["blocks"][0]["title"]
        assert c2["execution_state"] == "waiting_deps"
        assert c2["can_run"] is False

        # 2. Anti-bypass: PATCH column move & /send feedback & premature execution of dependent block all blocked (409/400)
        assert client.patch(f"/api/boards/cards/{c1['id']}", json={"column_status": "done"}).status_code == 409
        assert client.patch(f"/api/boards/cards/{c2['id']}", json={"column_status": "review"}).status_code == 409
        assert client.post(f"/api/boards/cards/{c1['id']}/send", json={"feedback": "试图绕过门控"}).status_code == 409
        assert client.post(f"/api/boards/cards/{c2['id']}/run", json={}).status_code in {400, 409}

        # 3. Bidirectional sync: run blk_1 from Board -> Plan Weave reflects in_review; reject from Board -> rework;
        # rerun from Plan Weave -> Board reflects review; approve from Board -> Plan Weave passed & blk_2 ready!
        sim = _make_turn_simulator(
            [
                {"status": "completed", "content": "第 1 轮脚手架完成：baseline.py 已就绪。"},
                {"status": "completed", "content": "第 2 轮返工完成：补充 5 折划分与随机种子校验。"},
            ]
        )
        monkeypatch.setattr(plan_weave, "execute_conversation_turn", sim)

        r_run = client.post(f"/api/boards/cards/{c1['id']}/run", json={})
        assert r_run.status_code == 200
        p_after_run = client.get(f"/api/plans/{plan_id}").json()["plan"]
        assert p_after_run["blocks"][0]["status"] == "in_review"
        b_after_run = client.get(f"/api/boards/{b1['id']}").json()["board"]
        c1_after_run = next(c for c in b_after_run["cards"] if c["id"] == c1["id"])
        assert c1_after_run["column_status"] == "review"
        assert c1_after_run["execution_state"] == "waiting_review"

        # Reject from Board dedicated review endpoint -> rework in both Board and Plan Weave
        r_rej = client.post(f"/api/boards/cards/{c1['id']}/review", json={"passed": False, "notes": "请补充随机种子校验"})
        assert r_rej.status_code == 200
        assert client.get(f"/api/plans/{plan_id}").json()["plan"]["blocks"][0]["status"] == "rework"
        c1_rework = next(c for c in r_rej.json()["board"]["cards"] if c["id"] == c1["id"])
        assert c1_rework["execution_state"] == "retryable"
        assert "随机种子" in c1_rework["review_notes"]

        # Re-run from Plan Weave -> Board automatically sees review state
        r_plan_run = client.post(f"/api/plans/{plan_id}/blocks/{blk1_id}/execute", json={})
        assert r_plan_run.status_code == 200
        b_mid = client.get(f"/api/boards/{b1['id']}").json()["board"]
        assert next(c for c in b_mid["cards"] if c["id"] == c1["id"])["column_status"] == "review"

        # Approve from Board -> blk_1 passed in Plan Weave AND blk_2 unlocks to ready in BOTH!
        r_pass = client.post(f"/api/boards/cards/{c1['id']}/review", json={"passed": True, "notes": "已核验通过"})
        assert r_pass.status_code == 200
        p_done = client.get(f"/api/plans/{plan_id}").json()["plan"]
        assert p_done["blocks"][0]["status"] == "passed"
        assert p_done["blocks"][1]["status"] == "ready"
        b_done = r_pass.json()["board"]
        assert next(c for c in b_done["cards"] if c["id"] == c1["id"])["column_status"] == "done"
        c2_unlocked = next(c for c in b_done["cards"] if c["id"] == c2["id"])
        assert c2_unlocked["execution_state"] == "ready"
        assert c2_unlocked["can_run"] is True


def test_plan_stale_version_deleted_plan_and_cross_project_protection(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Stale plan versions, deleted source plans, and cross-project links must forbid execution & review."""
    with TestClient(app) as client:
        proj_a = _create_project(client, f"BatchC Source A {uuid.uuid4().hex[:5]}")
        proj_b = _create_project(client, f"BatchC Source B {uuid.uuid4().hex[:5]}")

        plan = client.post("/api/plans", json={"project_id": proj_a["id"], "title": "源变更测试方案"}).json()["plan"]
        plan_id = plan["id"]
        board = client.post(f"/api/plans/{plan_id}/export-board").json()["board"]
        c1 = board["cards"][0]

        # 1. Revise plan v1 -> v2 (without re-exporting yet) -> v1 board card becomes stale & blocked!
        client.post(f"/api/plans/{plan_id}/annotations", json={"line_number": 3, "comment": "增加对照组", "severity": "must_fix"})
        rev = client.post(f"/api/plans/{plan_id}/revise", json={})
        assert rev.status_code == 200 and rev.json()["plan"]["version"] == 2

        stale_board = client.get(f"/api/boards/{board['id']}").json()["board"]
        c1_stale = next(c for c in stale_board["cards"] if c["id"] == c1["id"])
        assert c1_stale["source_state"] == "stale_version"
        assert c1_stale["can_run"] is False
        assert "v2" in c1_stale["run_disabled_reason"]
        assert client.post(f"/api/boards/cards/{c1['id']}/run", json={}).status_code == 409

        # Re-export refreshes the SAME cards to v2 without duplicates and restores executability
        re_exp = client.post(f"/api/plans/{plan_id}/export-board").json()["board"]
        assert re_exp["id"] == board["id"]
        assert len(re_exp["cards"]) == len(board["cards"])
        c1_fresh = next(c for c in re_exp["cards"] if c["id"] == c1["id"])
        assert c1_fresh["plan_version"] == 2
        assert c1_fresh["source_state"] == "synced"
        assert c1_fresh["can_run"] is True

        # 2. Cross-project board card pointing to proj_a's plan from proj_b's board -> blocked (409)!
        board_b = client.post("/api/boards", json={"project_id": proj_b["id"], "title": "项目 B 看板"}).json()["board"]
        cross_card = storage.create_board_card(
            board_id=board_b["id"],
            title="跨项目关联测试",
            source_kind="plan_block",
            plan_id=plan_id,
            plan_block_id=plan["blocks"][0]["id"],
            plan_version=2,
            requires_review=True,
        )
        assert client.post(f"/api/boards/cards/{cross_card['id']}/run", json={}).status_code == 409

        # 3. Delete source plan -> cards marked missing_plan and blocked from execution
        client.delete(f"/api/plans/{plan_id}")
        missing_board = client.get(f"/api/boards/{board['id']}").json()["board"]
        c1_missing = next(c for c in missing_board["cards"] if c["id"] == c1["id"])
        assert c1_missing["source_state"] == "missing_plan"
        assert c1_missing["can_run"] is False
        assert client.post(f"/api/boards/cards/{c1['id']}/run", json={}).status_code == 409


def test_cross_entry_concurrency_project_limits_and_confirmed_run_ready(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Concurrent launch across Plan Weave & Board must not double-dispatch; run-ready requires
    explicit confirmation, respects default project limit 2 across boards/tabs without blocking
    other projects, tolerates single-card failure, and never auto-continues deferred tasks."""
    with TestClient(app) as client:
        proj_a = _create_project(client, f"BatchC Limit A {uuid.uuid4().hex[:5]}")
        proj_b = _create_project(client, f"BatchC Limit B {uuid.uuid4().hex[:5]}")

        # Plan with 3 independent ready blocks (blk_1 + blk_4 + blk_5)
        plan = client.post("/api/plans", json={"project_id": proj_a["id"], "title": "并行限额方案"}).json()["plan"]
        plan_id = plan["id"]
        blk1_id = plan["blocks"][0]["id"]
        b4 = client.post(f"/api/plans/{plan_id}/blocks", json={"title": "独立实验块 B", "depends_on": []}).json()["block"]
        b5 = client.post(f"/api/plans/{plan_id}/blocks", json={"title": "独立实验块 C", "depends_on": []}).json()["block"]
        board_a = client.post(f"/api/plans/{plan_id}/export-board").json()["board"]
        assert board_a["max_parallel"] == 2

        c1 = next(c for c in board_a["cards"] if c["plan_block_id"] == blk1_id)
        c4 = next(c for c in board_a["cards"] if c["plan_block_id"] == b4["id"])
        c5 = next(c for c in board_a["cards"] if c["plan_block_id"] == b5["id"])

        # 1. Ready preview BEFORE confirmation executes NOTHING, shows 2 planned + 1 deferred + skipped deps
        prev = client.get(f"/api/boards/{board_a['id']}/ready-preview")
        assert prev.status_code == 200
        pv = prev.json()
        assert pv["max_parallel"] == 2
        assert pv["active_count"] == 0
        assert pv["available_slots"] == 2
        assert len(pv["planned_cards"]) == 2
        assert len(pv["deferred_cards"]) == 1
        assert len(pv["skipped_cards"]) >= 2  # blk_2 and blk_3 waiting on deps

        # Unconfirmed POST /run-ready must be rejected (400) with ZERO dispatches!
        r_unconf = client.post(
            f"/api/boards/{board_a['id']}/run-ready",
            json={"confirmed": False, "card_ids": [c1["id"], c4["id"]]},
        )
        assert r_unconf.status_code == 400

        # 2. Cross-entry concurrent launch of the SAME block (Plan Weave + Board) -> ONLY ONE runs!
        calls: list[dict[str, Any]] = []
        sim_cross = _make_turn_simulator(
            [{"delay_s": 0.12, "status": "running", "content": "", "keep_running_on_bus": True}],
            recorded=calls,
        )
        monkeypatch.setattr(plan_weave, "execute_conversation_turn", sim_cross)

        async def _dual_entry():
            return await asyncio.gather(
                plan_weave.execute_plan_block(plan_id, blk1_id),
                orchestrator.run_board_card(c1["id"]),
                return_exceptions=True,
            )

        res1, res2 = asyncio.run(_dual_entry())
        ok_n = sum(1 for r in (res1, res2) if isinstance(r, dict))
        err_n = sum(1 for r in (res1, res2) if isinstance(r, Exception))
        assert ok_n == 1 and err_n == 1
        assert len(calls) == 1
        cid_blk1 = (res1 if isinstance(res1, dict) else res2)["conversation_id"]

        # Now Project A has 1 running task (1/2) -> preview shows available_slots == 1
        pv2 = client.get(f"/api/boards/{board_a['id']}/ready-preview").json()
        assert pv2["active_count"] == 1
        assert pv2["available_slots"] == 1

        # Concurrent multi-tab POST /run-ready for [c4, c5] -> only 1 slot left, so TOTAL started == 1 (never exceeds 2!)
        calls_batch: list[dict[str, Any]] = []
        sim_batch = _make_turn_simulator(
            [{"delay_s": 0.08, "status": "running", "content": "", "keep_running_on_bus": True}],
            recorded=calls_batch,
        )
        monkeypatch.setattr(plan_weave, "execute_conversation_turn", sim_batch)

        async def _multi_tab_batch():
            return await asyncio.gather(
                orchestrator.run_ready_board_cards(board_a["id"], card_ids=[c4["id"], c5["id"]], confirmed=True),
                orchestrator.run_ready_board_cards(board_a["id"], card_ids=[c4["id"], c5["id"]], confirmed=True),
            )

        mb1, mb2 = asyncio.run(_multi_tab_batch())
        started_all = mb1["started"] + mb2["started"]
        assert len(started_all) == 1
        assert len(calls_batch) == 1
        cid_blk4 = started_all[0]["conversation_id"]

        # Project A is now at 2/2 -> launching c5 individually is rejected with 409!
        assert client.post(f"/api/boards/cards/{c5['id']}/run", json={}).status_code == 409

        # 3. Independent project limit: Project B can STILL launch 2 tasks even while Project A is 2/2!
        board_b = client.post("/api/boards", json={"project_id": proj_b["id"], "title": "项目 B 独立限额"}).json()["board"]
        cb1 = client.post(f"/api/boards/{board_b['id']}/cards", json={"title": "B 任务 1", "brief": "独立运行"}).json()["card"]
        cb2 = client.post(f"/api/boards/{board_b['id']}/cards", json={"title": "B 任务 2", "brief": "独立运行"}).json()["card"]
        # One fails on launch, one succeeds -> single failure does NOT stop the other!
        sim_b = _make_turn_simulator(
            [
                {"raise_exc": RuntimeError("单卡启动异常")},
                {"status": "completed", "content": "B 任务 2 成功交付结果。"},
            ]
        )
        monkeypatch.setattr(orchestrator, "execute_conversation_turn", sim_b)
        rb_batch = client.post(
            f"/api/boards/{board_b['id']}/run-ready",
            json={"confirmed": True, "card_ids": [cb1["id"], cb2["id"]]},
        )
        assert rb_batch.status_code == 200
        rb_data = rb_batch.json()
        assert len(rb_data["failed"]) == 1
        assert len(rb_data["started"]) == 1

        # Clean up live simulated runs on Project A -> c5 MUST remain waiting for user's next click (no auto-run!)
        for live_cid in (cid_blk1, cid_blk4):
            run = event_bus.get_run(live_cid)
            if run:
                storage.update_message(run.assistant_message_id, content="已完成", metadata={"status": "completed"})
                event_bus.finish_run(live_cid, status="completed")

        b_after = client.get(f"/api/boards/{board_a['id']}").json()["board"]
        c5_after = next(c for c in b_after["cards"] if c["id"] == c5["id"])
        assert c5_after["column_status"] == "todo"
        assert c5_after["execution_state"] == "ready"
        assert c5_after["running"] is False


def test_independent_card_binding_unrelated_chat_failures_restart_and_manual_compat(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Independent cards must bind only to their run_id + assistant_message_id, ignore unrelated chats,
    surface honest failure/restart states without fake success, and preserve manual/gathered compat."""
    with TestClient(app) as client:
        proj = _create_project(client, f"BatchC Indep {uuid.uuid4().hex[:5]}")
        board = client.post("/api/boards", json={"project_id": proj["id"], "title": "独立卡看板"}).json()["board"]
        card = client.post(
            f"/api/boards/{board['id']}/cards",
            json={"title": "独立盲审卡片", "brief": "核查对照表", "isolated": True},
        ).json()["card"]
        assert card["source_kind"] == "manual"
        assert card["is_plan_verified"] is False

        # 1. Failure modes: launch error, stopped, needs_api_key, missing_record -> NEVER fake review/done!
        monkeypatch.setattr(
            orchestrator,
            "execute_conversation_turn",
            _make_turn_simulator([{"raise_exc": RuntimeError("独立卡启动异常")}]),
        )
        assert client.post(f"/api/boards/cards/{card['id']}/run", json={}).status_code >= 400
        c_err = next(c for c in client.get(f"/api/boards/{board['id']}").json()["board"]["cards"] if c["id"] == card["id"])
        assert c_err["column_status"] == "todo"
        assert c_err["last_run_status"] == "launch_failed"
        assert "独立卡启动异常" in c_err["last_run_error"]

        monkeypatch.setattr(
            orchestrator,
            "execute_conversation_turn",
            _make_turn_simulator(
                [
                    {"status": "stopped", "content": "已停止"},
                    {"status": "needs_api_key", "content": "请配置密钥"},
                    {"omit_assistant_message": True},
                ]
            ),
        )
        for expected_st in ("stopped", "needs_api_key", "missing_record"):
            rr = client.post(f"/api/boards/cards/{card['id']}/run", json={})
            assert rr.status_code == 200
            cc = next(c for c in rr.json()["board"]["cards"] if c["id"] == card["id"])
            assert cc["column_status"] == "todo"
            assert cc["last_run_status"] == expected_st
            assert cc["last_run_error"]

        # 2. Process restart while card is running -> init_db recovers as interrupted (retryable, NOT review!)
        monkeypatch.setattr(
            orchestrator,
            "execute_conversation_turn",
            _make_turn_simulator([{"status": "running", "content": "", "keep_running_on_bus": True}]),
        )
        r_live = client.post(f"/api/boards/cards/{card['id']}/run", json={})
        assert r_live.status_code == 200
        live_cid = r_live.json()["conversation_id"]
        event_bus._runs.pop(live_cid, None)
        storage.init_db()
        storage.init_db()
        c_int = next(c for c in client.get(f"/api/boards/{board['id']}").json()["board"]["cards"] if c["id"] == card["id"])
        assert c_int["column_status"] == "todo"
        assert c_int["last_run_status"] == "interrupted"

        # 3. Clean completion -> enters review; unrelated chat in SAME conversation MUST NOT overwrite last_summary!
        monkeypatch.setattr(
            orchestrator,
            "execute_conversation_turn",
            _make_turn_simulator([{"status": "completed", "content": "BOUND_CARD_RESULT_OK"}]),
        )
        r_ok = client.post(f"/api/boards/cards/{card['id']}/run", json={})
        assert r_ok.status_code == 200
        c_ok = next(c for c in r_ok.json()["board"]["cards"] if c["id"] == card["id"])
        assert c_ok["column_status"] == "review"
        assert "BOUND_CARD_RESULT_OK" in c_ok["last_summary"]

        # Start & finish an unrelated normal chat run in the SAME conversation
        unrel_msg = storage.add_message(live_cid, "assistant", "UNRELATED_CHAT_SHOULD_NOT_STEAL", metadata={"status": "completed"})
        event_bus.start_run(live_cid, "unrel_run_999", unrel_msg["id"])
        _ = client.get(f"/api/boards/{board['id']}").json()
        event_bus.finish_run(live_cid, status="completed")
        c_after_chat = next(c for c in client.get(f"/api/boards/{board['id']}").json()["board"]["cards"] if c["id"] == card["id"])
        assert c_after_chat["column_status"] == "review"
        assert "BOUND_CARD_RESULT_OK" in c_after_chat["last_summary"]
        assert "UNRELATED_CHAT_SHOULD_NOT_STEAL" not in c_after_chat["last_summary"]

        # 4. Manual card move & gather compatibility still work cleanly without pretending plan pass
        mv = client.patch(f"/api/boards/cards/{card['id']}", json={"column_status": "done"})
        assert mv.status_code == 200
        assert mv.json()["card"]["column_status"] == "done"
        assert mv.json()["card"]["source_kind"] == "manual"
        assert mv.json()["card"]["is_plan_verified"] is False


def test_legacy_boards_sqlite_migration_is_idempotent_and_non_destructive(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Opening a pre-Batch-C SQLite DB lacking new board/card columns must migrate cleanly twice
    while preserving legacy manual/gathered cards and recovering stuck 'doing' cards honestly."""
    old_db = tmp_path / "pre_batch_c.db"
    now = time.time() - 3600
    with sqlite3.connect(old_db) as conn:
        conn.executescript(
            """
            CREATE TABLE projects (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, cwd TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL
            );
            CREATE TABLE research_boards (
                id TEXT PRIMARY KEY, project_id TEXT NOT NULL DEFAULT 'default',
                title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
                auto_run INTEGER NOT NULL DEFAULT 0, max_parallel INTEGER NOT NULL DEFAULT 3,
                default_runtime_kind TEXT NOT NULL DEFAULT 'native',
                default_engine_id TEXT NOT NULL DEFAULT 'primary',
                created_at REAL NOT NULL, updated_at REAL NOT NULL
            );
            CREATE TABLE board_cards (
                id TEXT PRIMARY KEY, board_id TEXT NOT NULL,
                title TEXT NOT NULL, brief TEXT NOT NULL DEFAULT '',
                column_status TEXT NOT NULL DEFAULT 'todo',
                runtime_kind TEXT NOT NULL DEFAULT 'native',
                engine_id TEXT NOT NULL DEFAULT 'primary',
                model TEXT NOT NULL DEFAULT '', effort TEXT NOT NULL DEFAULT 'high',
                isolated INTEGER NOT NULL DEFAULT 0, conversation_id TEXT NOT NULL DEFAULT '',
                last_summary TEXT NOT NULL DEFAULT '', order_index INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL, updated_at REAL NOT NULL
            );
            """
        )
        conn.execute("INSERT INTO projects VALUES ('p_oldc', 'Old C Proj', ?, '', ?)", (str(tmp_path / "ws"), now))
        conn.execute(
            "INSERT INTO research_boards VALUES ('b_oldc', 'p_oldc', 'Old Board', 'Desc', 0, 3, 'native', 'primary', ?, ?)",
            (now, now),
        )
        conn.execute(
            """
            INSERT INTO board_cards VALUES
            ('c_old_man', 'b_oldc', 'Old Manual', 'Manual brief', 'done', 'native', 'primary', '', 'high', 0, '', 'Done summary', 0, ?, ?),
            ('c_old_gath', 'b_oldc', 'Old Gathered', '从会话收拢（auto_pilot）', 'review', 'native', 'primary', '', 'high', 0, 'conv_g1', 'Old excerpt', 1, ?, ?),
            ('c_old_doing', 'b_oldc', 'Old Stuck Doing', 'Was running before restart', 'doing', 'native', 'primary', '', 'high', 0, 'conv_d1', '', 2, ?, ?)
            """,
            (now, now, now, now, now, now),
        )

    monkeypatch.setattr(storage, "DB_PATH", old_db)
    storage.init_db()
    storage.init_db()  # Idempotent second run

    b = orchestrator.get_board_synced("b_oldc")
    by_id = {c["id"]: c for c in b["cards"]}
    assert by_id["c_old_man"]["source_kind"] == "manual"
    assert by_id["c_old_man"]["column_status"] == "done"
    assert by_id["c_old_man"]["last_summary"] == "Done summary"
    assert by_id["c_old_gath"]["source_kind"] == "gathered_thread"
    assert by_id["c_old_gath"]["column_status"] == "review"
    assert by_id["c_old_doing"]["column_status"] == "todo"
    assert by_id["c_old_doing"]["last_run_status"] == "interrupted"


def test_simulated_time_lease_expiry_and_cross_cycle_no_infinite_continuation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Simulated time advancing past a stale reservation lease must free the slot cleanly,
    and completing one batch cycle must never auto-dispatch deferred tasks on subsequent polls."""
    from app.agents import dispatch_guard

    fake_now = {"t": 1_700_000_000.0}
    dispatch_guard.set_clock(lambda: fake_now["t"])
    try:
        with TestClient(app) as client:
            proj = _create_project(client, f"BatchC Clock {uuid.uuid4().hex[:5]}")
            pid = proj["id"]
            board = client.post("/api/boards", json={"project_id": pid, "title": "模拟时钟租约测试"}).json()["board"]
            c1 = client.post(f"/api/boards/{board['id']}/cards", json={"title": "卡 1", "brief": "T1"}).json()["card"]
            c2 = client.post(f"/api/boards/{board['id']}/cards", json={"title": "卡 2", "brief": "T2"}).json()["card"]
            c3 = client.post(f"/api/boards/{board['id']}/cards", json={"title": "卡 3", "brief": "T3"}).json()["card"]

            # Simulate an orphaned persisted reserved lease (e.g. crashed mid-reservation) occupying 1 slot
            storage.upsert_dispatch_lease(
                lease_key=f"card:{c1['id']}",
                project_id=pid,
                board_id=board["id"],
                card_id=c1["id"],
                status="reserved",
                expires_at=fake_now["t"] + 30.0,
                now=fake_now["t"],
            )
            pv1 = client.get(f"/api/boards/{board['id']}/ready-preview").json()
            assert pv1["active_count"] == 1 and pv1["available_slots"] == 1

            # Advance simulated clock by 31 seconds -> expired orphaned lease is pruned automatically!
            fake_now["t"] += 31.0
            pv2 = client.get(f"/api/boards/{board['id']}/ready-preview").json()
            assert pv2["active_count"] == 0 and pv2["available_slots"] == 2
            assert len(pv2["planned_cards"]) == 2 and len(pv2["deferred_cards"]) == 1

            # Dispatch confirmed batch of 2 -> completes cleanly; repeated GET polls MUST NOT auto-run deferred c3!
            calls: list[dict[str, Any]] = []
            monkeypatch.setattr(
                orchestrator,
                "execute_conversation_turn",
                _make_turn_simulator(
                    [
                        {"status": "completed", "content": "卡 1 完成"},
                        {"status": "completed", "content": "卡 2 完成"},
                    ],
                    recorded=calls,
                ),
            )
            r_batch = client.post(
                f"/api/boards/{board['id']}/run-ready",
                json={"confirmed": True, "card_ids": [c1["id"], c2["id"], c3["id"]]},
            )
            assert r_batch.status_code == 200
            assert len(r_batch.json()["started"]) == 2
            assert len(r_batch.json()["deferred"]) == 1

            # Advance simulated clock across multiple cycles and poll board repeatedly -> c3 stays idle, calls stays 2!
            for _ in range(4):
                fake_now["t"] += 600.0
                b_poll = client.get(f"/api/boards/{board['id']}").json()["board"]
                c3_st = next(x for x in b_poll["cards"] if x["id"] == c3["id"])
                assert c3_st["column_status"] == "todo"
                assert c3_st["running"] is False
            assert len(calls) == 2
    finally:
        dispatch_guard.set_clock(None)
