"""Offline unit & regression tests for Batch F1 grounded multi-role research capabilities.

100% offline: zero real model or external network calls.
Verifies:
1. Real HTTP overlap sweep-line telemetry (sequential vs overlapping intervals, non-null role fallback).
2. parallel.parse_plan resilience for prose/fenced JSON + strict graph validation.
3. discovery.evaluate strict negative-control rejection (ungrounded PASS, unknown E#,
   incomplete checklist, tampered evidence file) and markdown-tolerant valid PASS.
4. replication_research allowlist staging, tamper detection, cross-project isolation,
   model-required guard, local-model enablement, and bounded mode_params wiring.
5. Controlled small-model mode end-to-end offline production path:
   - real ToolExecutor read_file/profile_table evidence registration (no fake E# for missing files)
   - parallel worker execution + deterministic rule cross-check
   - Reviewer JSON rendering + strict discovery.evaluate negative controls (invalid/ungrounded/REVISE)
   - Failure manifest persistence (tasks, stages, call_telemetry, truncated status preserved on error).
6. Inline <tool_call> protocol parser in llm_client.
"""
from __future__ import annotations

import asyncio
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import config, main, storage
from app.agents import discovery, doi_review, fulltext, llm_client, parallel, replication_audit, replication_research, runtime
from app.agents.llm_client import LLMResponse
from app.agents.tools import ToolExecutor
from app.sse.bus import ActiveRunState

ROUND6_SOURCE = Path(__file__).resolve().parents[2] / "runtime" / "round6-source"


def test_http_concurrency_summary_distinguishes_sequential_and_overlapping():
    seq_only = [
        {"seq": 1, "role": "Worker:A", "task_id": "A", "t_start": 10.0, "t_end": 12.0},
        {"seq": 2, "role": "Worker:B", "task_id": "B", "t_start": 12.0, "t_end": 14.0},
    ]
    res_seq = discovery.summarize_http_concurrency(seq_only)
    assert res_seq["total_recorded_calls"] == 2
    assert res_seq["http_overlap_detected"] is False
    assert res_seq["max_concurrent_http"] == 1
    assert res_seq["max_overlap_ms"] == 0.0

    overlapping = [
        {"seq": 1, "role": "Planner", "task_id": "", "t_start": 1.0, "t_end": 2.0},
        {"seq": 2, "role": "Worker:A", "task_id": "A", "t_start": 2.5, "t_end": 5.0},
        {"seq": 3, "role": "Worker:B", "task_id": "B", "t_start": 2.7, "t_end": 4.9},
        {"seq": 4, "role": "Reviewer", "task_id": "", "t_start": 5.2, "t_end": 6.0},
    ]
    res_ov = discovery.summarize_http_concurrency(overlapping)
    assert res_ov["total_recorded_calls"] == 4
    assert res_ov["http_overlap_detected"] is True
    assert res_ov["max_concurrent_http"] == 2
    assert abs(res_ov["max_overlap_ms"] - 2200.0) < 1.0
    assert len(res_ov["overlapping_pairs"]) == 1
    assert res_ov["overlapping_pairs"][0]["role_a"] == "Worker:A"
    assert res_ov["overlapping_pairs"][0]["role_b"] == "Worker:B"


def test_parse_plan_extracts_prose_wrapped_json_and_rejects_cycles():
    wrapped = (
        "好的，下面是两个并行任务：\n"
        "```json\n"
        '{"workers":[{"id":"A","name":"原文分析员","scope":"读取 audit_record.json","depends_on":[]},'
        '{"id":"B","name":"数值核查员","scope":"读取 results.json","depends_on":[]}]}\n'
        "```\n请确认。"
    )
    parsed = parallel.parse_plan(wrapped)
    assert [w["task_id"] for w in parsed] == ["A", "B"]
    assert all(w["depends_on"] == [] for w in parsed)

    with pytest.raises(ValueError, match="环路"):
        parallel.parse_plan(
            '{"workers":[{"id":"A","name":"X","scope":"s","depends_on":["B"]},'
            '{"id":"B","name":"Y","scope":"s","depends_on":["A"]}]}'
        )


def test_discovery_evaluate_rejects_ungrounded_and_tampered_negative_controls(tmp_path):
    ws = tmp_path / "ws"
    ev = ws / "evidence"
    ev.mkdir(parents=True)
    res_file = ev / "results.json"
    res_file.write_text('{"primary":{"value":88.15679694}}', encoding="utf-8")
    executor = ToolExecutor(ws)
    stamp = discovery.file_stamp(executor, "evidence/results.json")

    state = ActiveRunState(conversation_id="c1", run_id="r1", assistant_message_id="m1")
    state.progress = {
        "round": 1,
        "checklist": ["核对主算数值", "核对证据边界"],
    }
    state.parts = [
        {
            "type": "tool",
            "id": "t1",
            "name": "read_file",
            "status": "done",
            "evidence_id": "E1",
            "round": 1,
            "file": stamp,
            "output": "88.15679694",
        }
    ]

    ok_text = (
        "- **CHECK 1:** PASS [E1] 主算与独立核对一致\n"
        "- **CHECK 2:** PASS [E1] 已说明未运行作者脚本\n"
        "**VERDICT:** PASS\n"
        "NEXT: 使用作者原始 R 脚本核实舍入顺序"
    )
    r_ok = discovery.evaluate(ok_text, state, executor)
    assert r_ok["verdict"] == "PASS"
    assert r_ok["evidence"] == ["E1"]

    no_ev = "CHECK 1: PASS 很好\nCHECK 2: PASS 很好\nVERDICT: PASS\n"
    assert discovery.evaluate(no_ev, state, executor)["verdict"] == "UNVERIFIED"

    fake_ev = "CHECK 1: PASS [E1]\nCHECK 2: PASS [E9]\nVERDICT: PASS\n"
    assert discovery.evaluate(fake_ev, state, executor)["verdict"] == "UNVERIFIED"

    missing_chk = "CHECK 1: PASS [E1]\nVERDICT: PASS\n"
    assert discovery.evaluate(missing_chk, state, executor)["verdict"] == "UNVERIFIED"

    res_file.write_text('{"primary":{"value":99.99}}', encoding="utf-8")
    assert discovery.evaluate(ok_text, state, executor)["verdict"] == "UNVERIFIED"


def test_inline_tool_call_parser_handles_qwen_format_and_ignores_disallowed():
    tools = [{"type": "function", "function": {"name": "read_file", "parameters": {}}}]
    raw = '准备读取文件\n<tool_call>{"name":"read_file","arguments":{"path":"evidence/results.json"}}</tool_call>'
    cleaned, calls = llm_client._extract_inline_tool_calls(raw, tools)
    assert cleaned == "准备读取文件"
    assert len(calls) == 1
    assert calls[0].name == "read_file"
    assert calls[0].arguments == {"path": "evidence/results.json"}

    disallowed = '<tool_call>{"name":"run_shell","arguments":{"command":"whoami"}}</tool_call>'
    cleaned2, calls2 = llm_client._extract_inline_tool_calls(disallowed, tools)
    assert calls2 == []
    assert "run_shell" in cleaned2


def test_controlled_review_rendering_never_fabricates_pass_or_evidence(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    executor = ToolExecutor(ws)
    state = ActiveRunState(conversation_id="c_neg", run_id="r_neg", assistant_message_id="m_neg")
    state.progress = {"round": 1, "checklist": ["检查1", "检查2"]}
    state.parts = []  # Zero executed tool evidence

    # 1. Invalid / truncated output stays raw -> discovery.evaluate rejects as UNVERIFIED
    bad_raw = '{"checks":[{"index":1,"verdict":"PASS"'
    rendered_bad = replication_research.render_review_json(bad_raw)
    assert rendered_bad == bad_raw
    assert discovery.evaluate(rendered_bad, state, executor)["verdict"] == "UNVERIFIED"

    # 2. Valid JSON claiming PASS with empty evidence_ids or nonexistent E1 -> UNVERIFIED
    ungrounded = json.dumps({
        "checks": [
            {"index": 1, "verdict": "PASS", "evidence_ids": [], "reason": "ok"},
            {"index": 2, "verdict": "PASS", "evidence_ids": ["E1"], "reason": "ok"},
        ],
        "overall_verdict": "PASS",
        "next_step": "进一步核查",
    })
    rendered_ungrounded = replication_research.render_review_json(ungrounded)
    assert "VERDICT: PASS" in rendered_ungrounded
    assert discovery.evaluate(rendered_ungrounded, state, executor)["verdict"] == "UNVERIFIED"

    # 3. REVISE verdict stays REVISE (never mapped to PASS)
    revise_json = json.dumps({
        "checks": [
            {"index": 1, "verdict": "REVISE", "evidence_ids": [], "reason": "缺少数值文件"},
            {"index": 2, "verdict": "BLOCKED", "evidence_ids": [], "reason": "无工具证据"},
        ],
        "overall_verdict": "REVISE",
        "next_step": "补充读取 results.json",
    })
    rendered_rev = replication_research.render_review_json(revise_json)
    assert discovery.evaluate(rendered_rev, state, executor)["verdict"] == "REVISE"


def test_grounded_research_loop_staging_allowlist_and_boundaries(tmp_path, monkeypatch):
    monkeypatch.setattr(doi_review, "available", lambda: False)

    async def _forbid_download(*args, **kwargs):
        raise AssertionError("Offline test must never touch network")

    monkeypatch.setattr(fulltext, "download", _forbid_download)

    with TestClient(main.app) as client:
        proj_a = storage.create_project("F1 离线单测项目A")
        proj_b = storage.create_project("F1 离线单测项目B")
        run_res = client.post(
            f"/api/projects/{proj_a['id']}/replications/run",
            json={"method": "example", "offline_cache": True},
        )
        assert run_res.status_code == 200, run_res.text
        run_id = run_res.json()["run"]["id"]

        cfg = config.load_config()
        cfg.chat.api_key = ""
        cfg.chat.base_url = "https://api.openai.com/v1"
        config.save_config(cfg)
        no_key = client.post(f"/api/projects/{proj_a['id']}/replications/{run_id}/research-loop", json={})
        assert no_key.status_code == 400

        cfg.chat.api_key = "sk-offline-unit-test-only"
        config.save_config(cfg)
        cross = client.post(f"/api/projects/{proj_b['id']}/replications/{run_id}/research-loop", json={})
        assert cross.status_code == 404

        captured: dict = {}

        async def _fake_exec(*, conversation_id, user_text, attachments=None, mode_params=None, **kwargs):
            captured["conversation_id"] = conversation_id
            captured["attachments"] = list(attachments or [])
            captured["mode_params"] = dict(mode_params or {})
            return {"run_id": "unit_r1", "user_message": {"id": "u1"}, "assistant_message": {"id": "a1"}}

        monkeypatch.setattr(replication_research, "execute_conversation_turn", _fake_exec)
        ok = client.post(
            f"/api/projects/{proj_a['id']}/replications/{run_id}/research-loop",
            json={"max_rounds": 2, "max_calls": 12, "parallelism": 2},
        )
        assert ok.status_code == 200, ok.text
        body = ok.json()
        staged = set(body["staged_evidence"])
        assert {"evidence/audit_record.json", "evidence/results.json", "evidence/diagnostics.json", "evidence/results_summary.csv"} <= staged
        conv = storage.get_conversation(body["conversation_id"])
        staged_disk = {p.name for p in (Path(conv["cwd"]) / "evidence").iterdir()}
        assert not (staged_disk & replication_audit.FORBIDDEN_PACK_NAMES)
        mp = captured["mode_params"]
        assert mp["table_only"] is True
        assert mp["sources"] == []
        assert mp["parallel"] is True
        assert mp["parallelism"] == 2
        assert mp["replication_grounded"] is True
        assert mp["controlled_small_model"] is False
        assert mp["skip_prepare"] is True

        # Local loopback model automatically activates controlled_small_model + real tool prepare
        cfg.chat.api_key = ""
        cfg.chat.base_url = "http://127.0.0.1:9931/v1"
        cfg.chat.model = "qwen2.5-0.5b-instruct-q4_k_m.gguf"
        config.save_config(cfg)
        health = client.get("/api/health").json()
        assert health["capabilities"]["chat_model_configured"] is True
        assert health["has_local_chat_model"] is True
        ok_local = client.post(
            f"/api/projects/{proj_a['id']}/replications/{run_id}/research-loop",
            json={"max_rounds": 2, "max_calls": 10, "parallelism": 2},
        )
        assert ok_local.status_code == 200, ok_local.text
        assert captured["mode_params"]["controlled_small_model"] is True
        assert captured["mode_params"]["skip_prepare"] is False


def test_controlled_small_model_e2e_and_failure_manifest_offline(tmp_path, monkeypatch):
    """Offline end-to-end verification of controlled small-model production path + failure manifest."""
    monkeypatch.setattr(doi_review, "available", lambda: False)

    async def _forbid_download(*args, **kwargs):
        raise AssertionError("Offline test must never touch network")

    monkeypatch.setattr(fulltext, "download", _forbid_download)

    with TestClient(main.app) as client:
        proj = storage.create_project("F1 受控小模型离线闭环")
        run_res = client.post(
            f"/api/projects/{proj['id']}/replications/run",
            json={"method": "example", "offline_cache": True},
        )
        assert run_res.status_code == 200
        run_id = run_res.json()["run"]["id"]

        cfg = config.load_config()
        cfg.chat.api_key = ""
        cfg.chat.base_url = "http://127.0.0.1:9931/v1"
        cfg.chat.model = "qwen2.5-0.5b-instruct-q4_k_m.gguf"
        config.save_config(cfg)

        # Case 1: Normal completion with real tool-backed [E1..E5] & deterministic concurrent worker overlap
        worker_entered = 0
        both_workers_in_flight = asyncio.Event()

        async def _offline_model_ok(*, messages, response_format=None, **kwargs):
            nonlocal worker_entered
            schema_name = ((response_format or {}).get("json_schema") or {}).get("name", "")
            if schema_name == "research_plan":
                return LLMResponse(
                    text=json.dumps({
                        "workers": [
                            {"id": "A", "name": "原文边界员", "scope": "核对论文页码与测量列[E1][E5]", "depends_on": []},
                            {"id": "B", "name": "数值核查员", "scope": "核对SVD/eigvalsh与n=342/333[E2][E3][E4]", "depends_on": []},
                        ]
                    }, ensure_ascii=False),
                    usage={"prompt_tokens": 300, "completion_tokens": 70, "total_tokens": 370},
                )
            if schema_name == "worker_analysis":
                worker_entered += 1
                if worker_entered >= 2:
                    both_workers_in_flight.set()
                else:
                    # Deterministically wait until the sibling worker is also in-flight (fails if serialized!)
                    await asyncio.wait_for(both_workers_in_flight.wait(), timeout=2.0)
                # Hold both concurrent workers in-flight together past discovery's >1ms overlap threshold
                await asyncio.sleep(0.02)
                return LLMResponse(
                    text=json.dumps({
                        "role_summary": "主算88.156797%直接舍入88.16%，n=342，全列n=333，原文88.15%需分项舍入解释。",
                        "key_findings": ["主算与核对一致为88.156797% [E2]", "全列完整n=333为88.086822% [E3]"],
                        "cited_evidence": ["E1", "E2", "E3"],
                        "limitations": ["未运行作者原始R脚本 [E5]"],
                    }, ensure_ascii=False),
                    usage={"prompt_tokens": 360, "completion_tokens": 95, "total_tokens": 455},
                )
            if schema_name == "independent_review":
                return LLMResponse(
                    text=json.dumps({
                        "checks": [
                            {"index": 1, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E1"], "reason": "原文第3页目标88.15%，4个测量列为 bill_length_mm、bill_depth_mm、flipper_length_mm、body_mass_g", "limitation": "仅验证指定指标"},
                            {"index": 2, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E2", "E3"], "reason": "四列完整n=342与全列完整n=333(88.086822%)一致", "limitation": "未检验插补策略"},
                            {"index": 3, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E2", "E3"], "reason": "双路88.156797%，直接舍入88.16%，分项舍入88.15%仅说明算术可能", "limitation": "无法确认作者脚本实现"},
                            {"index": 4, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E1", "E5"], "reason": "明确保留未运行作者原始R脚本缺口，不将推测说成已证实", "limitation": "需作者源码补充"},
                        ],
                        "overall_verdict": "PASS",
                        "next_step": "获取并复核作者原始 R 脚本以确认舍入顺序",
                    }, ensure_ascii=False),
                    usage={"prompt_tokens": 480, "completion_tokens": 130, "total_tokens": 610},
                )
            return LLMResponse(
                text=json.dumps({
                    "conclusion": "两路复算一致且边界明确，保留0.01%舍入差异待原始脚本核实。",
                    "deterministic_facts": ["SVD与eigvalsh均为88.156797%(n=342)", "全列完整n=333为88.086822%"],
                    "model_judgments": ["双角色与独立复核均指向分项舍入可解释但未最终证实"],
                    "unresolved_gaps": ["未运行作者原始R脚本"],
                    "next_suggestion": "核查作者原始R脚本舍入实现",
                }, ensure_ascii=False),
                usage={"prompt_tokens": 420, "completion_tokens": 120, "total_tokens": 540},
            )

        monkeypatch.setattr(runtime, "complete_chat", _offline_model_ok)
        launch = client.post(
            f"/api/projects/{proj['id']}/replications/{run_id}/research-loop",
            json={"max_rounds": 2, "max_calls": 10, "parallelism": 2},
        )
        assert launch.status_code == 200
        cid = launch.json()["conversation_id"]
        # Wait for background task to complete
        deadline = time.time() + 10.0
        conv_data = {}
        while time.time() < deadline:
            conv_data = client.get(f"/api/conversations/{cid}").json()
            if not conv_data["conversation"].get("running"):
                break
            time.sleep(0.05)
        prog = next(p for p in conv_data["messages"][-1]["parts"] if p.get("type") == "research_progress")
        assert prog["status"] == "completed"
        assert prog["outcome"] == "passed"
        manifest_path = Path(conv_data["conversation"]["cwd"]) / prog["folder"] / "manifest.json"
        m = json.loads(manifest_path.read_text(encoding="utf-8"))
        assert len(m["evidence"]) >= 4  # Real ToolExecutor E1..E5
        assert len(m["tasks"]) == 2
        assert m["http_concurrency"]["http_overlap_detected"] is True
        assert m["http_concurrency"]["max_concurrent_http"] == 2
        assert m["reviews"][0]["verdict"] == "PASS"

        # Case 2: Simulated length truncation at review -> failure manifest MUST preserve tasks, stages & truncated status
        async def _offline_model_truncate_review(*, messages, response_format=None, **kwargs):
            schema_name = ((response_format or {}).get("json_schema") or {}).get("name", "")
            if schema_name == "independent_review":
                return LLMResponse(
                    text='{"checks":[{"index":1',
                    usage={"prompt_tokens": 450, "completion_tokens": 380, "total_tokens": 830},
                    finish_reason="length",
                )
            return await _offline_model_ok(messages=messages, response_format=response_format, **kwargs)

        monkeypatch.setattr(runtime, "complete_chat", _offline_model_truncate_review)
        launch2 = client.post(
            f"/api/projects/{proj['id']}/replications/{run_id}/research-loop",
            json={"max_rounds": 2, "max_calls": 10, "parallelism": 2},
        )
        assert launch2.status_code == 200
        cid2 = launch2.json()["conversation_id"]
        deadline = time.time() + 10.0
        conv_data2 = {}
        while time.time() < deadline:
            conv_data2 = client.get(f"/api/conversations/{cid2}").json()
            if not conv_data2["conversation"].get("running"):
                break
            time.sleep(0.05)
        prog2 = next(p for p in conv_data2["messages"][-1]["parts"] if p.get("type") == "research_progress")
        assert prog2["status"] == "error"
        assert prog2.get("folder"), "Failure manifest folder must be persisted on error!"
        m2 = json.loads((Path(conv_data2["conversation"]["cwd"]) / prog2["folder"] / "manifest.json").read_text(encoding="utf-8"))
        assert len(m2["tasks"]) == 2, "Failed run manifest must retain completed parallel tasks"
        assert len(m2["stages"]) >= 3, "Failed run manifest must retain executed stages"
        assert len(m2["evidence"]) >= 4, "Failed run manifest must retain registered tool evidence"
        assert any(c.get("status") == "truncated" for c in m2["call_telemetry"])
        assert "上限" in m2["error"]
