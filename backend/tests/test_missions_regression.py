"""Regression tests for Batch B: Missions sprint evaluation validation, evidence gating, and source separation."""
from __future__ import annotations

import json
import uuid
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import storage
from app.agents import infra, missions
from app.agents.privacy import PrivacyBlockedError
from app.main import app
from app.sse.bus import event_bus


def _setup_signed_single_sprint_mission(
    client: TestClient,
    monkeypatch: pytest.MonkeyPatch,
    *,
    signed: bool = True,
    with_rich_output: bool = True,
    configure_model: bool = True,
    criteria: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Create a 1-sprint mission and (when requested) execute a real simulated bound attempt."""
    client.put(
        "/api/config",
        json={
            "chat": {
                "base_url": "https://api.openai.com/v1",
                "api_key": "sk-mock-test-key" if configure_model else "",
                "model": "mock-blind-eval",
            },
            "privacy": {"mode": "shield"},
        },
    )
    proj = client.post("/api/projects", json={"name": f"Mission Reg {uuid.uuid4().hex[:6]}"}).json()["project"]
    pid = proj["id"]
    mission = client.post(
        "/api/missions",
        json={
            "project_id": pid,
            "title": "单冲刺严格盲审回归",
            "objective": "验证冲刺契约与盲审严格校验",
            "template": "custom",
        },
    ).json()["mission"]
    sprint = mission["sprints"][0]
    crit = criteria or [
        {"id": "c1", "label": "可复现实验脚本", "check": "工作区落盘 CSV 与脚本文件", "threshold": "文件落盘", "required": True},
        {"id": "c2", "label": "定量指标与统计检验", "check": "报告 MAE 与 p < 0.05", "threshold": "含定量统计", "required": True},
    ]
    client.put(
        f"/api/missions/sprints/{sprint['id']}/contract",
        json={"status": "agreed" if signed else "draft", "criteria": crit},
    )
    gen_cid = ""
    if with_rich_output and signed:
        async def _sim_rich_turn(*, conversation_id: str, user_text: str, **kwargs: Any) -> dict[str, Any]:
            conv = storage.get_conversation(conversation_id)
            assert conv is not None
            (Path(conv["cwd"]) / "metrics.csv").write_text("model,mae\nours,0.018\nbaseline,0.032\n", encoding="utf-8")
            u_msg = storage.add_message(conversation_id, "user", user_text)
            a_msg = storage.add_message(
                conversation_id,
                "assistant",
                (
                    "已完成复算（DOI: 10.1038/s41524-024-99999-1）：主方法 MAE = 0.018 ± 0.002，"
                    "显著优于基线 0.032 ± 0.004 (paired Wilcoxon p = 0.003 < 0.05, 95% CI [0.010, 0.018])。"
                    "结果已写入工作区 metrics.csv。局限性（Limitations）：极端 OOD 分布下仍有误差。"
                ),
                parts=[{"id": "art_metrics", "type": "artifact", "path": "metrics.csv", "name": "metrics.csv"}],
                metadata={"status": "completed", "artifacts": ["metrics.csv"]},
            )
            return {"user_message": u_msg, "assistant_message": a_msg, "run_id": f"sim_{uuid.uuid4().hex[:8]}"}

        monkeypatch.setattr(missions, "execute_conversation_turn", _sim_rich_turn)
        run_resp = client.post(f"/api/missions/sprints/{sprint['id']}/run", json={})
        assert run_resp.status_code == 200
        gen_cid = run_resp.json()["conversation_id"]
    return {"project_id": pid, "mission_id": mission["id"], "sprint_id": sprint["id"], "gen_cid": gen_cid}


def _track_hooks(monkeypatch: pytest.MonkeyPatch) -> list[dict[str, Any]]:
    hook_calls: list[dict[str, Any]] = []

    async def _fake_hooks(event: str, payload: dict[str, Any], **kwargs: Any) -> dict[str, Any]:
        hook_calls.append({"event": event, "payload": payload})
        return {"blocked": False, "results": []}

    monkeypatch.setattr(infra, "run_lifecycle_hooks", _fake_hooks)
    return hook_calls


def _assert_no_pass_side_effects(client: TestClient, ctx: dict[str, Any], hook_calls: list[dict[str, Any]]) -> None:
    cards = client.get(f"/api/projects/{ctx['project_id']}/knowledge").json()["cards"]
    assert not any(c["card_type"] == "verified_finding" for c in cards)
    assert not any(h["event"] == "post_sprint_pass" for h in hook_calls)
    mission = client.get(f"/api/missions/{ctx['mission_id']}").json()["mission"]
    assert mission["status"] != "completed"
    assert mission["progress"]["passed"] == 0


def test_mission_evaluate_requires_signed_contract_and_not_running(monkeypatch: pytest.MonkeyPatch) -> None:
    """Automatic evaluation must reject unsigned draft contracts and actively running generators."""
    hook_calls = _track_hooks(monkeypatch)
    with TestClient(app) as client:
        # 1. Unsigned draft contract -> rejected before any evaluation
        ctx_draft = _setup_signed_single_sprint_mission(client, monkeypatch, signed=False, with_rich_output=False, configure_model=False)
        r_draft = client.post(f"/api/missions/sprints/{ctx_draft['sprint_id']}/evaluate", json={})
        assert r_draft.status_code in {400, 409}
        _assert_no_pass_side_effects(client, ctx_draft, hook_calls)

        # 2. Actively running generator -> rejected with 409
        ctx_run = _setup_signed_single_sprint_mission(client, monkeypatch, signed=True, with_rich_output=False, configure_model=False)

        async def _sim_live_running(*, conversation_id: str, user_text: str, **kwargs: Any) -> dict[str, Any]:
            u_msg = storage.add_message(conversation_id, "user", user_text)
            a_msg = storage.add_message(conversation_id, "assistant", "", metadata={"status": "running"})
            event_bus.start_run(conversation_id, "run_live_sprint", a_msg["id"])
            return {"user_message": u_msg, "assistant_message": a_msg, "run_id": "run_live_sprint"}

        monkeypatch.setattr(missions, "execute_conversation_turn", _sim_live_running)
        live_res = client.post(f"/api/missions/sprints/{ctx_run['sprint_id']}/run", json={})
        assert live_res.status_code == 200
        live_cid = live_res.json()["conversation_id"]
        try:
            r_running = client.post(f"/api/missions/sprints/{ctx_run['sprint_id']}/evaluate", json={})
            assert r_running.status_code == 409
            _assert_no_pass_side_effects(client, ctx_run, hook_calls)
        finally:
            if event_bus.get_run(live_cid):
                event_bus.finish_run(live_cid, status="stopped")


@pytest.mark.parametrize(
    "case_name,payload_text",
    [
        (
            "baseline_missing_required_and_string_false",
            json.dumps(
                {
                    "grades": [
                        {"criterion_id": "c1", "label": "可复现实验脚本", "score": 9, "passed": "false", "evidence": "metrics.csv", "critique": ""}
                    ],
                    "overall_passed": True,
                    "feedback_summary": "基线复现缺陷用例",
                }
            ),
        ),
        (
            "missing_required_c2",
            json.dumps(
                {
                    "grades": [
                        {"criterion_id": "c1", "label": "可复现实验脚本", "score": 9.0, "passed": True, "evidence": "metrics.csv", "critique": ""}
                    ],
                    "overall_passed": True,
                    "feedback_summary": "漏评 c2",
                }
            ),
        ),
        (
            "duplicate_criterion_id",
            json.dumps(
                {
                    "grades": [
                        {"criterion_id": "c1", "label": "脚本", "score": 9.0, "passed": True, "evidence": "metrics.csv", "critique": ""},
                        {"criterion_id": "c1", "label": "脚本重复", "score": 9.0, "passed": True, "evidence": "metrics.csv", "critique": ""},
                        {"criterion_id": "c2", "label": "统计", "score": 9.0, "passed": True, "evidence": "p=0.003", "critique": ""},
                    ],
                    "overall_passed": True,
                    "feedback_summary": "重复 ID",
                }
            ),
        ),
        (
            "unknown_criterion_id",
            json.dumps(
                {
                    "grades": [
                        {"criterion_id": "c1", "label": "脚本", "score": 9.0, "passed": True, "evidence": "metrics.csv", "critique": ""},
                        {"criterion_id": "c2", "label": "统计", "score": 9.0, "passed": True, "evidence": "p=0.003", "critique": ""},
                        {"criterion_id": "c_unknown", "label": "虚构条款", "score": 10.0, "passed": True, "evidence": "ok", "critique": ""},
                    ],
                    "overall_passed": True,
                    "feedback_summary": "未知条款 ID",
                }
            ),
        ),
        (
            "non_bool_overall_passed_string_true",
            json.dumps(
                {
                    "grades": [
                        {"criterion_id": "c1", "label": "脚本", "score": 9.0, "passed": True, "evidence": "metrics.csv", "critique": ""},
                        {"criterion_id": "c2", "label": "统计", "score": 9.0, "passed": True, "evidence": "p=0.003", "critique": ""},
                    ],
                    "overall_passed": "true",
                    "feedback_summary": "字符串 true overall_passed",
                }
            ),
        ),
        (
            "non_bool_overall_passed_string_false",
            json.dumps(
                {
                    "grades": [
                        {"criterion_id": "c1", "label": "脚本", "score": 9.0, "passed": True, "evidence": "metrics.csv", "critique": ""},
                        {"criterion_id": "c2", "label": "统计", "score": 9.0, "passed": True, "evidence": "p=0.003", "critique": ""},
                    ],
                    "overall_passed": "false",
                    "feedback_summary": "字符串 false overall_passed",
                }
            ),
        ),
        (
            "bool_as_score",
            json.dumps(
                {
                    "grades": [
                        {"criterion_id": "c1", "label": "脚本", "score": True, "passed": True, "evidence": "metrics.csv", "critique": ""},
                        {"criterion_id": "c2", "label": "统计", "score": 9.0, "passed": True, "evidence": "p=0.003", "critique": ""},
                    ],
                    "overall_passed": True,
                    "feedback_summary": "布尔当分数",
                }
            ),
        ),
        (
            "nan_score",
            '{"grades":[{"criterion_id":"c1","label":"脚本","score":NaN,"passed":true,"evidence":"metrics.csv","critique":""},{"criterion_id":"c2","label":"统计","score":9.0,"passed":true,"evidence":"p=0.003","critique":""}],"overall_passed":true,"feedback_summary":"NaN 分数"}',
        ),
        (
            "inf_score",
            '{"grades":[{"criterion_id":"c1","label":"脚本","score":Infinity,"passed":true,"evidence":"metrics.csv","critique":""},{"criterion_id":"c2","label":"统计","score":9.0,"passed":true,"evidence":"p=0.003","critique":""}],"overall_passed":true,"feedback_summary":"Infinity 分数"}',
        ),
        (
            "out_of_range_score_high",
            json.dumps(
                {
                    "grades": [
                        {"criterion_id": "c1", "label": "脚本", "score": 12.5, "passed": True, "evidence": "metrics.csv", "critique": ""},
                        {"criterion_id": "c2", "label": "统计", "score": 9.0, "passed": True, "evidence": "p=0.003", "critique": ""},
                    ],
                    "overall_passed": True,
                    "feedback_summary": "超范围高分",
                }
            ),
        ),
        (
            "out_of_range_score_negative",
            json.dumps(
                {
                    "grades": [
                        {"criterion_id": "c1", "label": "脚本", "score": -1.0, "passed": False, "evidence": "无", "critique": "差"},
                        {"criterion_id": "c2", "label": "统计", "score": 9.0, "passed": True, "evidence": "p=0.003", "critique": ""},
                    ],
                    "overall_passed": True,
                    "feedback_summary": "负分",
                }
            ),
        ),
        (
            "empty_evidence_on_passed_item",
            json.dumps(
                {
                    "grades": [
                        {"criterion_id": "c1", "label": "脚本", "score": 9.0, "passed": True, "evidence": "   ", "critique": ""},
                        {"criterion_id": "c2", "label": "统计", "score": 9.0, "passed": True, "evidence": "p=0.003", "critique": ""},
                    ],
                    "overall_passed": True,
                    "feedback_summary": "无证据却声称通过",
                }
            ),
        ),
        (
            "null_evidence_on_passed_item",
            json.dumps(
                {
                    "grades": [
                        {"criterion_id": "c1", "label": "脚本", "score": 9.0, "passed": True, "evidence": None, "critique": ""},
                        {"criterion_id": "c2", "label": "统计", "score": 9.0, "passed": True, "evidence": "p=0.003", "critique": ""},
                    ],
                    "overall_passed": True,
                    "feedback_summary": "null 证据却声称通过",
                }
            ),
        ),
        (
            "raw_score_6_999_must_not_round_up_to_pass",
            json.dumps(
                {
                    "grades": [
                        {"criterion_id": "c1", "label": "脚本", "score": 6.999, "passed": True, "evidence": "metrics.csv", "critique": ""},
                        {"criterion_id": "c2", "label": "统计", "score": 6.999, "passed": True, "evidence": "p=0.003", "critique": ""},
                    ],
                    "overall_passed": True,
                    "feedback_summary": "原始分 6.999 不得四舍五入达标",
                }
            ),
        ),
        (
            "raw_avg_6_999_must_not_round_up_to_pass",
            json.dumps(
                {
                    "grades": [
                        {"criterion_id": "c1", "label": "脚本", "score": 7.0, "passed": True, "evidence": "metrics.csv", "critique": ""},
                        {"criterion_id": "c2", "label": "统计", "score": 6.998, "passed": True, "evidence": "p=0.003", "critique": ""},
                    ],
                    "overall_passed": True,
                    "feedback_summary": "原始均分 6.999 不得四舍五入达标",
                }
            ),
        ),
        (
            "unparseable_garbage",
            "这不是合法 JSON，模型幻觉直接输出纯文本说通过。",
        ),
    ],
)
def test_mission_blind_eval_rejects_invalid_model_outputs_without_keyword_fallback(
    case_name: str,
    payload_text: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Invalid/incomplete/malformed model responses must never pass or fall back to keyword grading."""
    hook_calls = _track_hooks(monkeypatch)

    async def _fake_chat(**kwargs: Any):
        return SimpleNamespace(text=payload_text)

    monkeypatch.setattr(missions, "complete_chat", _fake_chat)

    with TestClient(app) as client:
        ctx = _setup_signed_single_sprint_mission(client, monkeypatch, signed=True, with_rich_output=True, configure_model=True)
        resp = client.post(f"/api/missions/sprints/{ctx['sprint_id']}/evaluate", json={})
        assert resp.status_code == 200, case_name
        ev = resp.json()["evaluation"]
        sprint = resp.json()["mission"]["sprints"][0]
        assert ev["overall_passed"] is False, case_name
        assert sprint["status"] == "needs_rework", case_name
        if case_name in {
            "empty_evidence_on_passed_item",
            "null_evidence_on_passed_item",
            "raw_score_6_999_must_not_round_up_to_pass",
            "raw_avg_6_999_must_not_round_up_to_pass",
        }:
            assert ev["evaluator_mode"] == "llm_blind:mock-blind-eval", case_name
            if case_name in {"raw_score_6_999_must_not_round_up_to_pass", "raw_avg_6_999_must_not_round_up_to_pass"}:
                assert ev["overall_score"] < 7.0, case_name
            else:
                assert ev["grades"][0]["passed"] is False, case_name
        else:
            assert ev["evaluator_mode"] == "llm_blind_error:mock-blind-eval", case_name
            assert ev["overall_score"] == 0.0, case_name
        assert ev["evaluator_mode"] != "deterministic_audit", case_name
        assert ev["evaluator_mode"] != "offline_precheck", case_name
        _assert_no_pass_side_effects(client, ctx, hook_calls)


def test_mission_blind_eval_exception_and_privacy_block(monkeypatch: pytest.MonkeyPatch) -> None:
    """Model exception must not fallback to keyword pass; PrivacyBlockedError must still propagate as 403."""
    hook_calls = _track_hooks(monkeypatch)
    with TestClient(app) as client:
        # 1. Model runtime exception -> recorded as failed llm_blind_error, never keyword pass
        ctx_err = _setup_signed_single_sprint_mission(client, monkeypatch, signed=True, with_rich_output=True, configure_model=True)

        async def _raise_err(**kwargs: Any):
            raise RuntimeError("simulated model API timeout")

        monkeypatch.setattr(missions, "complete_chat", _raise_err)
        r_err = client.post(f"/api/missions/sprints/{ctx_err['sprint_id']}/evaluate", json={})
        assert r_err.status_code == 200
        assert r_err.json()["evaluation"]["overall_passed"] is False
        assert r_err.json()["evaluation"]["evaluator_mode"].startswith("llm_blind_error:")
        assert r_err.json()["mission"]["sprints"][0]["status"] == "needs_rework"
        _assert_no_pass_side_effects(client, ctx_err, hook_calls)

        # 2. PrivacyBlockedError -> HTTP 403, no evaluation or side effects
        ctx_priv = _setup_signed_single_sprint_mission(client, monkeypatch, signed=True, with_rich_output=True, configure_model=True)

        async def _raise_priv(**kwargs: Any):
            raise PrivacyBlockedError("local_only 模式已阻止向远程盲审端点发送数据")

        monkeypatch.setattr(missions, "complete_chat", _raise_priv)
        r_priv = client.post(f"/api/missions/sprints/{ctx_priv['sprint_id']}/evaluate", json={})
        assert r_priv.status_code == 403
        _assert_no_pass_side_effects(client, ctx_priv, hook_calls)


def test_mission_offline_precheck_cannot_verify_or_trigger_hooks(monkeypatch: pytest.MonkeyPatch) -> None:
    """Offline keyword precheck alone must never write verified_finding, trigger post_sprint_pass, or complete mission."""
    hook_calls = _track_hooks(monkeypatch)
    with TestClient(app) as client:
        ctx = _setup_signed_single_sprint_mission(client, monkeypatch, signed=True, with_rich_output=True, configure_model=False)
        resp = client.post(f"/api/missions/sprints/{ctx['sprint_id']}/evaluate", json={})
        assert resp.status_code == 200
        ev = resp.json()["evaluation"]
        sprint = resp.json()["mission"]["sprints"][0]
        assert ev["evaluator_mode"] == "offline_precheck"
        assert ev["overall_score"] >= 7.0
        assert ev["overall_passed"] is False
        assert sprint["status"] == "evaluating"
        _assert_no_pass_side_effects(client, ctx, hook_calls)


def test_mission_valid_blind_eval_and_manual_verdict_positive_and_rework(monkeypatch: pytest.MonkeyPatch) -> None:
    """Valid blind LLM evaluation and explicit manual verdicts both work cleanly with honest source labels."""
    hook_calls = _track_hooks(monkeypatch)

    async def _good_blind_chat(**kwargs: Any):
        return SimpleNamespace(
            text=json.dumps(
                {
                    "grades": [
                        {
                            "criterion_id": "c1",
                            "label": "可复现实验脚本",
                            "score": 8.8,
                            "passed": True,
                            "evidence": "工作区已落盘 metrics.csv 并包含 ours/baseline 对比表",
                            "critique": "满足复现落盘要求",
                        },
                        {
                            "criterion_id": "c2",
                            "label": "定量指标与统计检验",
                            "score": 9.2,
                            "passed": True,
                            "evidence": "报告 MAE = 0.018 ± 0.002 vs 0.032 ± 0.004，Wilcoxon p = 0.003",
                            "critique": "统计检验完备",
                        },
                    ],
                    "overall_passed": True,
                    "feedback_summary": "独立盲审核验全部必选条款达标。",
                },
                ensure_ascii=False,
            )
        )

    monkeypatch.setattr(missions, "complete_chat", _good_blind_chat)

    with TestClient(app) as client:
        # 1. Valid LLM blind review -> passes, writes verified_finding, triggers post_sprint_pass, completes mission
        ctx_llm = _setup_signed_single_sprint_mission(client, monkeypatch, signed=True, with_rich_output=True, configure_model=True)
        r_llm = client.post(f"/api/missions/sprints/{ctx_llm['sprint_id']}/evaluate", json={})
        assert r_llm.status_code == 200
        ev_llm = r_llm.json()["evaluation"]
        m_llm = r_llm.json()["mission"]
        assert ev_llm["evaluator_mode"] == "llm_blind:mock-blind-eval"
        assert ev_llm["overall_passed"] is True
        assert ev_llm["overall_score"] == 9.0
        assert m_llm["sprints"][0]["status"] == "passed"
        assert m_llm["status"] == "completed"
        cards = client.get(f"/api/projects/{ctx_llm['project_id']}/knowledge").json()["cards"]
        assert any(c["card_type"] == "verified_finding" for c in cards)
        assert any(h["event"] == "post_sprint_pass" and h["payload"]["sprint_id"] == ctx_llm["sprint_id"] for h in hook_calls)

        # 2. Manual rework -> needs_rework, no verified_finding, no hook, mission stays active
        hook_calls.clear()
        ctx_man = _setup_signed_single_sprint_mission(client, monkeypatch, signed=True, with_rich_output=True, configure_model=False)
        r_rework = client.post(
            f"/api/missions/sprints/{ctx_man['sprint_id']}/evaluate",
            json={"force_verdict": "rework", "manual_note": "人工抽检发现误差线缺失"},
        )
        assert r_rework.status_code == 200
        assert r_rework.json()["evaluation"]["evaluator_mode"] == "manual_verdict"
        assert r_rework.json()["evaluation"]["overall_passed"] is False
        assert r_rework.json()["mission"]["sprints"][0]["status"] == "needs_rework"
        _assert_no_pass_side_effects(client, ctx_man, hook_calls)

        # 3. Manual pass -> passes with manual_verdict source and promotes mission
        r_pass = client.post(
            f"/api/missions/sprints/{ctx_man['sprint_id']}/evaluate",
            json={"force_verdict": "pass", "manual_note": "研究者复核原始表格确认无误"},
        )
        assert r_pass.status_code == 200
        assert r_pass.json()["evaluation"]["evaluator_mode"] == "manual_verdict"
        assert r_pass.json()["evaluation"]["overall_passed"] is True
        assert r_pass.json()["mission"]["sprints"][0]["status"] == "passed"
        assert r_pass.json()["mission"]["status"] == "completed"
        man_cards = client.get(f"/api/projects/{ctx_man['project_id']}/knowledge").json()["cards"]
        assert any(c["card_type"] == "verified_finding" for c in man_cards)


def test_mission_blind_eval_requires_explicit_overall_pass_avg_threshold_and_generator_evidence(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Automatic pass requires model overall_passed=True, avg >= 7.0, and actual generator evidence."""
    hook_calls = _track_hooks(monkeypatch)

    with TestClient(app) as client:
        # 1. Model explicitly sets overall_passed=False despite high item scores -> must NOT pass
        async def _overall_false(**kwargs: Any):
            return SimpleNamespace(
                text=json.dumps(
                    {
                        "grades": [
                            {"criterion_id": "c1", "label": "脚本", "score": 8.5, "passed": True, "evidence": "metrics.csv", "critique": ""},
                            {"criterion_id": "c2", "label": "统计", "score": 8.5, "passed": True, "evidence": "p=0.003", "critique": ""},
                        ],
                        "overall_passed": False,
                        "feedback_summary": "整体实验对照仍需补强",
                    }
                )
            )

        monkeypatch.setattr(missions, "complete_chat", _overall_false)
        ctx_of = _setup_signed_single_sprint_mission(client, monkeypatch, signed=True, with_rich_output=True, configure_model=True)
        r_of = client.post(f"/api/missions/sprints/{ctx_of['sprint_id']}/evaluate", json={})
        assert r_of.status_code == 200
        assert r_of.json()["evaluation"]["overall_passed"] is False
        assert r_of.json()["mission"]["sprints"][0]["status"] == "needs_rework"
        _assert_no_pass_side_effects(client, ctx_of, hook_calls)

        # 2. Optional criterion pulls average below 7.0 even though required passes -> must NOT pass
        async def _low_avg(**kwargs: Any):
            return SimpleNamespace(
                text=json.dumps(
                    {
                        "grades": [
                            {"criterion_id": "c1", "label": "脚本", "score": 7.5, "passed": True, "evidence": "metrics.csv", "critique": ""},
                            {"criterion_id": "c2", "label": "可选加分项", "score": 4.0, "passed": False, "evidence": "缺失", "critique": "未做"},
                        ],
                        "overall_passed": True,
                        "feedback_summary": "必选过了但均分不足",
                    }
                )
            )

        monkeypatch.setattr(missions, "complete_chat", _low_avg)
        ctx_avg = _setup_signed_single_sprint_mission(
            client,
            monkeypatch,
            signed=True,
            with_rich_output=True,
            configure_model=True,
            criteria=[
                {"id": "c1", "label": "脚本", "check": "落盘脚本", "threshold": "落盘", "required": True},
                {"id": "c2", "label": "可选加分项", "check": "额外消融", "threshold": "可选", "required": False},
            ],
        )
        r_avg = client.post(f"/api/missions/sprints/{ctx_avg['sprint_id']}/evaluate", json={})
        assert r_avg.status_code == 200
        assert r_avg.json()["evaluation"]["overall_passed"] is False
        assert r_avg.json()["evaluation"]["overall_score"] < 7.0
        _assert_no_pass_side_effects(client, ctx_avg, hook_calls)

        # 3. No generator output & no workspace files -> must NOT pass even if model would say yes
        async def _always_yes(**kwargs: Any):
            return SimpleNamespace(
                text=json.dumps(
                    {
                        "grades": [
                            {"criterion_id": "c1", "label": "脚本", "score": 9.0, "passed": True, "evidence": "幻觉证据", "critique": ""},
                            {"criterion_id": "c2", "label": "统计", "score": 9.0, "passed": True, "evidence": "幻觉证据", "critique": ""},
                        ],
                        "overall_passed": True,
                        "feedback_summary": "放水通过",
                    }
                )
            )

        monkeypatch.setattr(missions, "complete_chat", _always_yes)
        ctx_no_ev = _setup_signed_single_sprint_mission(client, monkeypatch, signed=True, with_rich_output=False, configure_model=True)
        r_no_ev = client.post(f"/api/missions/sprints/{ctx_no_ev['sprint_id']}/evaluate", json={})
        assert r_no_ev.status_code == 200
        assert r_no_ev.json()["evaluation"]["overall_passed"] is False
        assert r_no_ev.json()["mission"]["sprints"][0]["status"] == "needs_rework"
        _assert_no_pass_side_effects(client, ctx_no_ev, hook_calls)
