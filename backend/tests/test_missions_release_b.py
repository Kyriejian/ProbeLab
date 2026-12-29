"""Batch B regression tests: persistent Sprint execution records, strict review binding,
artifact isolation, contract change/race guards, duplicate pass idempotency, restart recovery,
and legacy unbound compatibility.
"""
from __future__ import annotations

import asyncio
import json
import sqlite3
import time
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import storage
from app.agents import infra, missions
from app.main import app
from app.sse.bus import event_bus


def _create_signed_mission(
    client: TestClient,
    *,
    configure_model: bool = True,
    criteria: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    client.put(
        "/api/config",
        json={
            "chat": {
                "base_url": "https://api.openai.com/v1",
                "api_key": "sk-mock-batch-b" if configure_model else "",
                "model": "mock-batch-b-eval",
            },
            "privacy": {"mode": "shield"},
        },
    )
    proj = client.post("/api/projects", json={"name": f"BatchB {uuid.uuid4().hex[:6]}"}).json()["project"]
    pid = proj["id"]
    mission = client.post(
        "/api/missions",
        json={
            "project_id": pid,
            "title": "Batch B 冲刺执行与绑定验证",
            "objective": "验证每次尝试独立落库、严控产物边界与并发评审一致",
            "template": "custom",
        },
    ).json()["mission"]
    sprint = mission["sprints"][0]
    crit = criteria or [
        {"id": "c1", "label": "可复现实验脚本", "check": "产出脚本与定量结果表", "threshold": "文件落盘", "required": True},
        {"id": "c2", "label": "定量指标与统计检验", "check": "汇报 MAE 与显著性检验", "threshold": "含数值与 p 值", "required": True},
    ]
    ctr = client.put(
        f"/api/missions/sprints/{sprint['id']}/contract",
        json={"status": "agreed", "criteria": crit},
    ).json()["contract"]
    return {
        "project_id": pid,
        "mission_id": mission["id"],
        "sprint_id": sprint["id"],
        "contract_id": ctr["id"],
        "criteria": crit,
    }


def _track_hooks(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    async def _fake_hooks(event: str, payload: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        calls.append({"event": event, "payload": payload})
        return {"blocked": False, "results": []}

    monkeypatch.setattr(infra, "run_lifecycle_hooks", _fake_hooks)
    return calls


def _install_simulated_runner(
    monkeypatch: pytest.MonkeyPatch,
    *,
    outcomes: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Patch missions.execute_conversation_turn with deterministic offline turn simulation."""
    recorded_calls: list[dict[str, Any]] = []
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
        recorded_calls.append({"conversation_id": conversation_id, "user_text": user_text, "spec": spec})

        if spec.get("delay_s"):
            await asyncio.sleep(float(spec["delay_s"]))
        if spec.get("raise_exc"):
            raise spec["raise_exc"]

        conv = storage.get_conversation(conversation_id)
        assert conv is not None
        cwd = Path(conv["cwd"])

        for rel, content in (spec.get("write_files") or {}).items():
            target = cwd / rel
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")

        user_msg = storage.add_message(conversation_id, "user", user_text)
        run_id = f"simrun_{uuid.uuid4().hex[:8]}"
        asst_status = str(spec.get("status") or "completed")
        declared_artifacts = list(spec.get("declared_artifacts") or [])
        parts = list(spec.get("parts") or [])
        for art in declared_artifacts:
            parts.append({"id": f"art_{uuid.uuid4().hex[:6]}", "type": "artifact", "path": art, "name": Path(art).name})

        if spec.get("omit_assistant_message"):
            return {
                "user_message": user_msg,
                "assistant_message": {"id": f"missing_msg_{uuid.uuid4().hex[:6]}"},
                "run_id": run_id,
            }

        asst_msg = storage.add_message(
            conversation_id,
            "assistant",
            str(spec.get("content") or ""),
            parts=parts,
            metadata={
                "status": asst_status,
                "error": str(spec.get("error") or ""),
                "artifacts": declared_artifacts,
            },
        )
        if spec.get("keep_running_on_bus"):
            event_bus.start_run(conversation_id, run_id, asst_msg["id"])
        return {"user_message": user_msg, "assistant_message": asst_msg, "run_id": run_id}

    monkeypatch.setattr(missions, "execute_conversation_turn", _sim_turn)
    return recorded_calls


def test_execution_records_failure_modes_restart_recovery_and_concurrent_launch(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Every sprint run must persist an independent attempt record; launch error, stopped,
    needs_api_key, missing_record, and process restart must be traceable, retryable, and
    blocked from automatic pass; concurrent launches must never dispatch twice."""
    with TestClient(app) as client:
        ctx = _create_signed_mission(client, configure_model=True)
        sid = ctx["sprint_id"]
        mid = ctx["mission_id"]

        # 1. Launch exception -> persisted as retryable launch_failed attempt, cannot auto-pass
        _install_simulated_runner(monkeypatch, outcomes=[{"raise_exc": RuntimeError("模拟启动器崩溃")}])
        r_launch_err = client.post(f"/api/missions/sprints/{sid}/run", json={})
        assert r_launch_err.status_code >= 400
        sp = client.get(f"/api/missions/{mid}").json()["mission"]["sprints"][0]
        assert len(sp["attempts"]) == 1
        assert sp["attempts"][0]["status"] == "launch_failed"
        assert "模拟启动器崩溃" in sp["attempts"][0]["error_detail"]
        assert sp["attempts"][0]["contract_id"] == ctx["contract_id"]
        assert sp["attempts"][0]["contract_snapshot"]["criteria"]
        assert client.post(f"/api/missions/sprints/{sid}/evaluate", json={}).status_code == 409

        # 2. Retry -> stopped, needs_api_key, missing_record -> each recorded distinctly & cannot auto-pass
        _install_simulated_runner(
            monkeypatch,
            outcomes=[
                {"status": "stopped", "content": "已手动停止"},
                {"status": "needs_api_key", "content": "尚未配置对话模型"},
                {"omit_assistant_message": True},
            ],
        )
        for expected_status in ("stopped", "needs_api_key", "missing_record"):
            rr = client.post(f"/api/missions/sprints/{sid}/run", json={})
            assert rr.status_code == 200
            sp = client.get(f"/api/missions/{mid}").json()["mission"]["sprints"][0]
            assert sp["attempts"][-1]["status"] == expected_status
            assert sp["status"] == "failed"
            assert client.post(f"/api/missions/sprints/{sid}/evaluate", json={}).status_code == 409

        # 3. Process restart while an attempt is running -> init_db recovers as interrupted & retryable
        _install_simulated_runner(
            monkeypatch,
            outcomes=[{"status": "running", "content": "", "keep_running_on_bus": True}],
        )
        r_live = client.post(f"/api/missions/sprints/{sid}/run", json={})
        assert r_live.status_code == 200
        sp_live = r_live.json()["mission"]["sprints"][0]
        live_cid = sp_live["generator_conversation_id"]
        assert sp_live["attempts"][-1]["status"] == "running"

        # Simulate process restart: clear in-memory bus & run storage.init_db() twice (idempotent!)
        event_bus._runs.pop(live_cid, None)
        storage.init_db()
        storage.init_db()
        sp_after = client.get(f"/api/missions/{mid}").json()["mission"]["sprints"][0]
        assert sp_after["attempts"][-1]["status"] == "interrupted"
        assert sp_after["status"] == "failed"
        assert client.post(f"/api/missions/sprints/{sid}/evaluate", json={}).status_code == 409

        # 4. Concurrent launch attempts via asyncio.gather -> only ONE dispatches, the other gets 409
        calls = _install_simulated_runner(
            monkeypatch,
            outcomes=[
                {
                    "delay_s": 0.12,
                    "status": "completed",
                    "content": "并发唯一执行完成：MAE=0.014, p=0.002",
                    "write_files": {"concurrent_result.csv": "mae\n0.014\n"},
                    "declared_artifacts": ["concurrent_result.csv"],
                }
            ],
        )

        async def _dual_launch():
            return await asyncio.gather(
                missions.run_sprint_generator(sid),
                missions.run_sprint_generator(sid),
                return_exceptions=True,
            )

        res_a, res_b = asyncio.run(_dual_launch())
        ok_count = sum(1 for r in (res_a, res_b) if isinstance(r, dict))
        conflict_count = sum(1 for r in (res_a, res_b) if isinstance(r, missions.MissionStateConflictError))
        assert ok_count == 1 and conflict_count == 1
        assert len(calls) == 1


def test_review_inputs_preview_and_artifacts_scoped_strictly_to_bound_attempt(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Blind review input, preview, and workspace_files must belong ONLY to the bound attempt:
    no last-3-replies concatenation, no unrelated chat leakage, no pre-existing old files,
    no sensitive files, and no absolute/traversal paths."""
    with TestClient(app) as client:
        ctx = _create_signed_mission(client, configure_model=True)
        sid = ctx["sprint_id"]
        mid = ctx["mission_id"]

        # Create conversation in advance with pre-existing old file, sensitive files, and old chat replies
        _install_simulated_runner(
            monkeypatch,
            outcomes=[
                {
                    "status": "completed",
                    "content": "OLD_ATTEMPT_REPLY_1: MAE=0.099",
                    "write_files": {
                        "old_attempt.csv": "old\n1\n",
                        ".env": "OPENAI_API_KEY=sk-secret-do-not-leak\n",
                        "secrets.json": '{"token": "top-secret"}',
                        "private.key": "-----BEGIN PRIVATE KEY-----",
                    },
                    "declared_artifacts": ["old_attempt.csv", ".env", "secrets.json"],
                }
            ],
        )
        r1 = client.post(f"/api/missions/sprints/{sid}/run", json={})
        assert r1.status_code == 200
        gen_cid = r1.json()["conversation_id"]
        gen_conv = storage.get_conversation(gen_cid)
        assert gen_conv is not None
        cwd = Path(gen_conv["cwd"])

        # Add an outside file and an unrelated normal chat message in the same conversation
        outside_file = cwd.parent / "other_task_leak.csv"
        outside_file.write_text("secret_other_task\n", encoding="utf-8")
        storage.add_message(gen_cid, "assistant", "UNRELATED_CHAT_NOISE_XYZ", metadata={"status": "completed"})

        # Run Attempt 2 producing fresh_metrics.csv (declared) AND diff_only_ablation.csv (via before/after workspace diff)
        _install_simulated_runner(
            monkeypatch,
            outcomes=[
                {
                    "status": "completed",
                    "content": "ATTEMPT_2_GROUNDED: MAE=0.015 ± 0.001, p=0.002",
                    "write_files": {
                        "fresh_metrics.csv": "model,mae\nours,0.015\n",
                        "diff_only_ablation.csv": "variant,mae\nfull,0.015\nno_norm,0.029\n",
                        ".env.local": "SECRET=leak2\n",
                        "vault.pem": "CERT",
                    },
                    "declared_artifacts": [
                        "fresh_metrics.csv",
                        str(outside_file),
                        "../other_task_leak.csv",
                        ".env",
                        ".env.local",
                        "vault.pem",
                    ],
                }
            ],
        )
        r2 = client.post(f"/api/missions/sprints/{sid}/run", json={})
        assert r2.status_code == 200

        # Add ANOTHER unrelated chat message AFTER Attempt 2 completed -> must NOT hijack preview or eval!
        storage.add_message(gen_cid, "assistant", "POST_RUN_UNRELATED_CHAT_999", metadata={"status": "completed"})

        sp = client.get(f"/api/missions/{mid}").json()["mission"]["sprints"][0]
        assert "ATTEMPT_2_GROUNDED" in sp["generator_preview"]
        assert "POST_RUN_UNRELATED_CHAT_999" not in sp["generator_preview"]
        assert "UNRELATED_CHAT_NOISE_XYZ" not in sp["generator_preview"]
        assert sp["workspace_files"] == ["diff_only_ablation.csv", "fresh_metrics.csv"]

        # Capture exact payload sent to blind LLM evaluator
        seen_payloads: list[str] = []

        async def _capture_eval(*, messages: list[dict[str, Any]], **kwargs: Any):
            seen_payloads.append("\n".join(str(m.get("content") or "") for m in messages))
            return SimpleNamespace(
                text=json.dumps(
                    {
                        "grades": [
                            {"criterion_id": "c1", "label": "脚本", "score": 9.0, "passed": True, "evidence": "fresh_metrics.csv", "critique": "ok"},
                            {"criterion_id": "c2", "label": "指标", "score": 9.1, "passed": True, "evidence": "MAE=0.015, p=0.002", "critique": "ok"},
                        ],
                        "overall_passed": True,
                        "feedback_summary": "仅基于第 2 次尝试真实产出通过。",
                    }
                )
            )

        monkeypatch.setattr(missions, "complete_chat", _capture_eval)
        ev_resp = client.post(f"/api/missions/sprints/{sid}/evaluate", json={})
        assert ev_resp.status_code == 200
        assert seen_payloads
        prompt = seen_payloads[0]
        assert "ATTEMPT_2_GROUNDED" in prompt
        assert "fresh_metrics.csv" in prompt
        assert "OLD_ATTEMPT_REPLY_1" not in prompt
        assert "UNRELATED_CHAT_NOISE_XYZ" not in prompt
        assert "POST_RUN_UNRELATED_CHAT_999" not in prompt
        assert "old_attempt.csv" not in prompt
        assert "other_task_leak.csv" not in prompt
        assert ".env" not in prompt
        assert "secrets.json" not in prompt
        assert "private.key" not in prompt
        assert "vault.pem" not in prompt


def test_contract_mutation_resign_race_recheck_and_duplicate_pass_idempotency(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """In-place same-ID contract edit, re-signing, or a newer run must prevent stale review commit
    (including mid-flight during async model wait); concurrent/duplicate pass commits only once
    with zero duplicate cards or hooks; offline precheck followed by manual/LLM pass works."""
    hook_calls = _track_hooks(monkeypatch)
    with TestClient(app) as client:
        ctx = _create_signed_mission(client, configure_model=False)
        sid = ctx["sprint_id"]
        mid = ctx["mission_id"]
        pid = ctx["project_id"]

        # Attempt 1 runs cleanly
        _install_simulated_runner(
            monkeypatch,
            outcomes=[
                {
                    "status": "completed",
                    "content": "MAE = 0.016 ± 0.001, paired Wilcoxon p = 0.002, DOI: 10.1000/test. Limitations: OOD.",
                    "write_files": {"run1.csv": "mae\n0.016\n"},
                    "declared_artifacts": ["run1.csv"],
                }
            ],
        )
        r1 = client.post(f"/api/missions/sprints/{sid}/run", json={})
        assert r1.status_code == 200

        # 1. Offline precheck first -> evaluating (advisory), no card, no hook
        ev_pre = client.post(f"/api/missions/sprints/{sid}/evaluate", json={})
        assert ev_pre.status_code == 200
        assert ev_pre.json()["evaluation"]["evaluator_mode"] == "offline_precheck"
        assert ev_pre.json()["evaluation"]["overall_passed"] is False
        assert not hook_calls

        # 2. In-place SAME-ID contract edit -> old attempt cannot be auto-evaluated against new contract!
        r_edit = client.put(
            f"/api/missions/sprints/{sid}/contract",
            json={
                "status": "agreed",
                "bump_version": False,
                "criteria": [
                    {"id": "c1", "label": "新增严格门槛", "check": "必须 5 折交叉验证", "threshold": "5 folds", "required": True},
                    {"id": "c2", "label": "定量指标与统计检验", "check": "汇报 MAE 与 p < 0.01", "threshold": "p < 0.01", "required": True},
                ],
            },
        )
        assert r_edit.status_code == 200
        assert r_edit.json()["contract"]["id"] == ctx["contract_id"]  # SAME ID!
        assert client.post(f"/api/missions/sprints/{sid}/evaluate", json={}).status_code == 409

        # 3. Re-run Attempt 2 under updated contract, then mutate contract MID-FLIGHT while LLM awaits!
        client.put(
            "/api/config",
            json={"chat": {"base_url": "https://api.openai.com/v1", "api_key": "sk-mock-b", "model": "mock-race"}},
        )
        _install_simulated_runner(
            monkeypatch,
            outcomes=[
                {
                    "status": "completed",
                    "content": "5-fold MAE = 0.014 ± 0.001, p = 0.001",
                    "write_files": {"run2.csv": "mae\n0.014\n"},
                    "declared_artifacts": ["run2.csv"],
                }
            ],
        )
        r2 = client.post(f"/api/missions/sprints/{sid}/run", json={})
        assert r2.status_code == 200
        att2_id = r2.json()["mission"]["sprints"][0]["attempts"][-1]["id"]

        async def _midflight_mutate_eval(**kwargs: Any):
            # Re-sign contract while blind LLM network request is in flight!
            storage.save_sprint_contract(
                sprint_id=sid,
                criteria=ctx["criteria"],
                status="agreed",
                note="评审等待期间重新签署了契约",
                bump_version=False,
            )
            return SimpleNamespace(
                text=json.dumps(
                    {
                        "grades": [
                            {"criterion_id": "c1", "label": "新增严格门槛", "score": 9.5, "passed": True, "evidence": "run2.csv", "critique": "ok"},
                            {"criterion_id": "c2", "label": "指标", "score": 9.5, "passed": True, "evidence": "p=0.001", "critique": "ok"},
                        ],
                        "overall_passed": True,
                        "feedback_summary": "过期响应不应落库",
                    }
                )
            )

        monkeypatch.setattr(missions, "complete_chat", _midflight_mutate_eval)
        r_stale = client.post(f"/api/missions/sprints/{sid}/evaluate", json={})
        assert r_stale.status_code == 409
        sp_stale = client.get(f"/api/missions/{mid}").json()["mission"]["sprints"][0]
        assert sp_stale["status"] != "passed"
        assert not any(e.get("attempt_id") == att2_id and e.get("overall_passed") for e in sp_stale["evaluations"])
        assert not hook_calls

        # 4. Run Attempt 3 under re-signed contract, run explicit offline precheck EVEN with model configured,
        # verify mid-flight NEW attempt also blocks stale evaluation, then run Attempt 4 with TWO concurrent passes!
        _install_simulated_runner(
            monkeypatch,
            outcomes=[
                {
                    "status": "completed",
                    "content": "Attempt 3 precheck target: MAE = 0.013 ± 0.001, p = 0.001, DOI: 10.1000/a3",
                    "write_files": {"run3.csv": "mae\n0.013\n"},
                    "declared_artifacts": ["run3.csv"],
                },
                {
                    "status": "completed",
                    "content": "Attempt 4 final: MAE = 0.012 ± 0.001, p = 0.0005",
                    "write_files": {"run4.csv": "mae\n0.012\n"},
                    "declared_artifacts": ["run4.csv"],
                },
            ],
        )
        r3 = client.post(f"/api/missions/sprints/{sid}/run", json={})
        assert r3.status_code == 200

        # Explicit offline precheck works even when model is configured (advisory only)
        r3_pre = client.post(f"/api/missions/sprints/{sid}/evaluate", json={"mode": "offline_precheck"})
        assert r3_pre.status_code == 200
        assert r3_pre.json()["evaluation"]["evaluator_mode"] == "offline_precheck"
        assert r3_pre.json()["evaluation"]["overall_passed"] is False
        assert not hook_calls

        # Mid-flight NEW run launched while Attempt 3's blind eval is waiting -> stale eval rejected (409)!
        async def _midflight_new_run_eval(**kwargs: Any):
            await missions.run_sprint_generator(sid)
            return SimpleNamespace(
                text=json.dumps(
                    {
                        "grades": [
                            {"criterion_id": "c1", "label": "脚本", "score": 9.1, "passed": True, "evidence": "run3.csv", "critique": "ok"},
                            {"criterion_id": "c2", "label": "指标", "score": 9.1, "passed": True, "evidence": "p=0.001", "critique": "ok"},
                        ],
                        "overall_passed": True,
                        "feedback_summary": "第 3 次尝试旧评审不应写入第 4 次尝试",
                    }
                )
            )

        monkeypatch.setattr(missions, "complete_chat", _midflight_new_run_eval)
        assert client.post(f"/api/missions/sprints/{sid}/evaluate", json={}).status_code == 409
        assert not hook_calls

        sp_att4 = client.get(f"/api/missions/{mid}").json()["mission"]["sprints"][0]
        att3 = sp_att4["attempts"][-1]
        assert att3["attempt_number"] == 4

        async def _slow_pass_eval(**kwargs: Any):
            await asyncio.sleep(0.08)
            return SimpleNamespace(
                text=json.dumps(
                    {
                        "grades": [
                            {"criterion_id": "c1", "label": "脚本", "score": 9.3, "passed": True, "evidence": "run4.csv", "critique": "ok"},
                            {"criterion_id": "c2", "label": "指标", "score": 9.4, "passed": True, "evidence": "MAE=0.012, p=0.0005", "critique": "ok"},
                        ],
                        "overall_passed": True,
                        "feedback_summary": "第 4 次尝试独立盲审通过。",
                    }
                )
            )

        monkeypatch.setattr(missions, "complete_chat", _slow_pass_eval)

        async def _parallel_eval():
            return await asyncio.gather(
                missions.evaluate_sprint_independent(sid),
                missions.evaluate_sprint_independent(sid),
                return_exceptions=True,
            )

        ev_a, ev_b = asyncio.run(_parallel_eval())
        ok_evals = [x for x in (ev_a, ev_b) if isinstance(x, dict)]
        conflict_evals = [x for x in (ev_a, ev_b) if isinstance(x, missions.MissionStateConflictError)]
        assert len(ok_evals) == 1
        assert len(conflict_evals) == 1

        # Verify EXACTLY ONE passing evaluation, ONE knowledge card, ONE post_sprint_pass hook, and exact attempt linkage!
        sp_done = client.get(f"/api/missions/{mid}").json()["mission"]["sprints"][0]
        assert sp_done["status"] == "passed"
        assert sp_done["passed_attempt_id"] == att3["id"]
        passing_evals = [e for e in sp_done["evaluations"] if e["overall_passed"]]
        assert len(passing_evals) == 1
        assert passing_evals[0]["attempt_id"] == att3["id"]
        assert len([h for h in hook_calls if h["event"] == "post_sprint_pass"]) == 1
        cards = client.get(f"/api/projects/{pid}/knowledge?card_type=verified_finding&status=active").json()["cards"]
        assert len(cards) == 1
        assert cards[0]["verification_source"] == "mission_llm_blind"
        assert f"第 {att3['attempt_number']} 次尝试" in cards[0]["source_label"]

        # Duplicate manual pass on already-passed sprint must also be blocked (409) without re-firing hooks!
        r_dup_man = client.post(
            f"/api/missions/sprints/{sid}/evaluate",
            json={"force_verdict": "pass", "manual_note": "重复点击通过"},
        )
        assert r_dup_man.status_code == 409
        assert len([h for h in hook_calls if h["event"] == "post_sprint_pass"]) == 1


def test_legacy_unbound_sprint_readable_and_manual_only_without_guessing_messages(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Legacy sprints without sprint_attempts records must remain readable and manually handleable,
    and must NEVER guess the latest conversation message or workspace files for auto blind review."""
    hook_calls = _track_hooks(monkeypatch)
    with TestClient(app) as client:
        ctx = _create_signed_mission(client, configure_model=True)
        sid = ctx["sprint_id"]
        mid = ctx["mission_id"]
        pid = ctx["project_id"]

        # Simulate legacy DB state: generator_conversation_id + attempt_count=1 + old chat message, ZERO sprint_attempts
        conv = client.post("/api/conversations", json={"project_id": pid, "title": "Legacy Gen"}).json()["conversation"]
        (Path(conv["cwd"]) / "legacy_old.csv").write_text("a,b\n1,2\n", encoding="utf-8")
        storage.add_message(conv["id"], "assistant", "LEGACY_UNBOUND_MESSAGE_TEXT", metadata={"status": "completed"})
        storage.update_mission_sprint(sid, generator_conversation_id=conv["id"], attempt_count=1, status="evaluating")

        # 1. Readable cleanly, flagged as legacy_unbound, does NOT guess preview or workspace_files
        sp = client.get(f"/api/missions/{mid}").json()["mission"]["sprints"][0]
        assert sp["legacy_unbound"] is True
        assert sp["attempts"] == []
        assert sp["generator_preview"] == ""
        assert sp["workspace_files"] == []

        # 2. Automatic blind review refuses to guess legacy message -> 409
        r_auto = client.post(f"/api/missions/sprints/{sid}/evaluate", json={})
        assert r_auto.status_code == 409
        assert not hook_calls

        # 3. Manual verdict still works cleanly and marks source as manual_verdict (separate from llm_blind)
        r_man = client.post(
            f"/api/missions/sprints/{sid}/evaluate",
            json={"force_verdict": "pass", "manual_note": "旧版记录人工复查原始目录确认通过"},
        )
        assert r_man.status_code == 200
        assert r_man.json()["evaluation"]["evaluator_mode"] == "manual_verdict"
        assert r_man.json()["mission"]["sprints"][0]["status"] == "passed"
        cards = client.get(f"/api/projects/{pid}/knowledge?card_type=verified_finding&status=active").json()["cards"]
        assert len(cards) == 1
        assert cards[0]["verification_source"] == "mission_manual_verdict"


def test_legacy_sqlite_migration_for_batch_b_is_idempotent(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Opening a pre-Batch-B SQLite DB lacking sprint_attempts and new columns must migrate cleanly twice."""
    old_db = tmp_path / "pre_batch_b.db"
    now = time.time() - 3600
    with sqlite3.connect(old_db) as conn:
        conn.executescript(
            """
            CREATE TABLE projects (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, cwd TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '', created_at REAL NOT NULL
            );
            CREATE TABLE research_missions (
                id TEXT PRIMARY KEY, project_id TEXT NOT NULL DEFAULT 'default',
                title TEXT NOT NULL, objective TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'active',
                generator_runtime_kind TEXT NOT NULL DEFAULT 'native',
                generator_engine_id TEXT NOT NULL DEFAULT 'primary',
                evaluator_runtime_kind TEXT NOT NULL DEFAULT 'native',
                evaluator_engine_id TEXT NOT NULL DEFAULT 'primary',
                shared_summary TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL, updated_at REAL NOT NULL
            );
            CREATE TABLE mission_sprints (
                id TEXT PRIMARY KEY, mission_id TEXT NOT NULL,
                sprint_number INTEGER NOT NULL DEFAULT 1,
                title TEXT NOT NULL, description TEXT NOT NULL DEFAULT '',
                status TEXT NOT NULL DEFAULT 'pending',
                generator_conversation_id TEXT NOT NULL DEFAULT '',
                evaluator_conversation_id TEXT NOT NULL DEFAULT '',
                attempt_count INTEGER NOT NULL DEFAULT 0,
                max_attempts INTEGER NOT NULL DEFAULT 3,
                created_at REAL NOT NULL, updated_at REAL NOT NULL
            );
            CREATE TABLE sprint_contracts (
                id TEXT PRIMARY KEY, sprint_id TEXT NOT NULL,
                version INTEGER NOT NULL DEFAULT 1,
                criteria_json TEXT NOT NULL DEFAULT '[]',
                negotiation_log_json TEXT NOT NULL DEFAULT '[]',
                status TEXT NOT NULL DEFAULT 'draft',
                created_at REAL NOT NULL, updated_at REAL NOT NULL
            );
            CREATE TABLE sprint_evaluations (
                id TEXT PRIMARY KEY, sprint_id TEXT NOT NULL,
                contract_id TEXT NOT NULL, attempt_number INTEGER NOT NULL DEFAULT 1,
                generator_conversation_id TEXT NOT NULL DEFAULT '',
                evaluator_conversation_id TEXT NOT NULL DEFAULT '',
                grades_json TEXT NOT NULL DEFAULT '[]',
                overall_score REAL NOT NULL DEFAULT 0.0,
                overall_passed INTEGER NOT NULL DEFAULT 0,
                feedback_summary TEXT NOT NULL DEFAULT '',
                evaluator_mode TEXT NOT NULL DEFAULT 'deterministic_audit',
                created_at REAL NOT NULL
            );
            """
        )
        conn.execute("INSERT INTO projects VALUES ('p_leg', 'Legacy P', ?, '', ?)", (str(tmp_path / "ws"), now))
        conn.execute(
            "INSERT INTO research_missions VALUES ('m_leg', 'p_leg', 'Old Mission', 'Obj', 'active', 'native', 'primary', 'native', 'primary', '', ?, ?)",
            (now, now),
        )
        conn.execute(
            "INSERT INTO mission_sprints VALUES ('s_leg', 'm_leg', 1, 'S1', 'Desc', 'evaluating', 'conv_old', '', 1, 3, ?, ?)",
            (now, now),
        )
        conn.execute(
            "INSERT INTO sprint_contracts VALUES ('c_leg', 's_leg', 1, '[{\"id\":\"c1\",\"label\":\"L\",\"check\":\"C\",\"threshold\":\"T\",\"required\":true}]', '[]', 'agreed', ?, ?)",
            (now, now),
        )
        conn.execute(
            "INSERT INTO sprint_evaluations VALUES ('e_leg', 's_leg', 'c_leg', 1, 'conv_old', '', '[]', 8.0, 0, 'Old eval', 'offline_precheck', ?)",
            (now,),
        )

    monkeypatch.setattr(storage, "DB_PATH", old_db)
    storage.init_db()
    storage.init_db()  # Idempotent second run

    m = storage.get_mission("m_leg")
    assert m is not None
    sp = m["sprints"][0]
    assert sp["id"] == "s_leg"
    assert sp["attempts"] == []
    assert sp["active_contract"]["contract_hash"]
    assert sp["active_contract"]["revision"] == 1
    assert sp["evaluations"][0]["id"] == "e_leg"
    assert sp["evaluations"][0]["attempt_id"] == ""
