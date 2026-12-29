"""100% offline unit & API tests for Batch F2: comparison, evidence traceback, and automatic diagnostics.

Zero real model calls, zero gateway calls, zero reading real config or secrets.
Uses isolated PROBELAB_DATA_DIR, read-only public Horst-2022 inputs, and read-only sanitized
F1 manifests (run-horst-pca & run-horst-pca-v2) purely as offline replay fixtures.
"""
from __future__ import annotations

import copy
import json
import time
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app import main, storage
from app.agents import discovery, doi_review, fulltext, replication_audit, replication_research, research_diagnostics

REPO_ROOT = Path(__file__).resolve().parents[2]
F1_R1_MANIFEST = REPO_ROOT / "runtime" / "release-f1" / "run-horst-pca" / "f1_manifest.json"
F1_R2_MANIFEST = REPO_ROOT / "runtime" / "release-f1" / "run-horst-pca-v2" / "f1_manifest.json"


def _seed_offline_replication_and_research(client: TestClient, project_id: str) -> dict[str, str]:
    """Create two real offline replication runs + two sanitized multi-role research runs (R1 truncated, R2 blocked)."""
    r1 = client.post(
        f"/api/projects/{project_id}/replications/run",
        json={"method": "example", "offline_cache": True, "sensitivity": True, "cloud": False, "ocr": "off"},
    )
    assert r1.status_code == 200, r1.text
    rep_run_1 = r1.json()["run"]

    r2 = client.post(
        f"/api/projects/{project_id}/replications/run",
        json={"method": "example", "offline_cache": True, "sensitivity": False, "cloud": False, "ocr": "off"},
    )
    assert r2.status_code == 200, r2.text
    rep_run_2 = r2.json()["run"]

    # Load verified evidence blobs from rep_run_1 via production helper
    _run_obj, blobs, hashes = replication_research._load_verified_evidence_blobs(project_id, rep_run_1["id"])

    # Research Run A: Offline sanitized replay of F1 Round 1 (output truncated at review, 0 evidence, tasks A & B)
    conv_a = storage.create_conversation(
        project_id=project_id,
        title="回放 · F1 首轮长输出截断（脱敏离线）",
        workspace_mode="auto_discovery",
        workflow_mode="auto_pilot",
        execution_style="loop",
        metadata={"source_replication_run_id": rep_run_1["id"], "grounded_evidence_hashes": hashes, "offline_replay": True},
    )
    cwd_a = Path(conv_a["cwd"])
    (cwd_a / "evidence").mkdir(parents=True, exist_ok=True)
    for fname, raw in blobs.items():
        (cwd_a / "evidence" / fname).write_bytes(raw)
    run_dir_a = cwd_a / "runs" / "replay_r1_trunc"
    run_dir_a.mkdir(parents=True, exist_ok=True)
    prog_a = {
        "type": "research_progress",
        "id": "research_progress",
        "mode": "discovery",
        "run_id": "replay_r1_trunc",
        "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf",
        "status": "error",
        "phase": "review",
        "round": 1,
        "max_rounds": 2,
        "calls": 5,
        "max_calls": 12,
        "elapsed": 175.0,
        "updated": time.time(),
        "outcome": "",
        "activity": "执行异常",
        "folder": "runs/replay_r1_trunc",
        "last_error": "模型输出已达到上限，本次回答不完整。",
        "reviews": [],
        "source_replication_run_id": rep_run_1["id"],
        "call_telemetry": [
            {"seq": 1, "round": 1, "phase": "plan", "role": "Planner", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "attempt": 1, "retries": 0, "t_start": 10.0, "t_end": 32.8, "duration_s": 22.8, "prompt_tokens": 1824, "completion_tokens": 74, "finish_reason": "stop", "status": "ok"},
            {"seq": 2, "round": 1, "phase": "work", "role": "Worker:A", "task_id": "A", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "attempt": 1, "retries": 0, "t_start": 33.0, "t_end": 82.6, "duration_s": 49.6, "prompt_tokens": 2369, "completion_tokens": 96, "finish_reason": "stop", "status": "ok"},
            {"seq": 3, "round": 1, "phase": "work", "role": "Worker:B", "task_id": "B", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "attempt": 1, "retries": 0, "t_start": 33.2, "t_end": 81.6, "duration_s": 48.4, "prompt_tokens": 2371, "completion_tokens": 73, "finish_reason": "stop", "status": "ok"},
            {"seq": 4, "round": 1, "phase": "review", "role": "Reviewer", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "attempt": 1, "retries": 0, "t_start": 83.0, "t_end": 175.0, "duration_s": 92.0, "prompt_tokens": 2704, "completion_tokens": 1392, "finish_reason": "length", "status": "truncated"},
        ],
    }
    manifest_a = {
        **prog_a,
        "error": "模型输出已达到上限，本次回答不完整。",
        "tasks": [
            {"round": 1, "task_id": "A", "name": "数据核对", "depends_on": [], "status": "done", "seconds": 49.78},
            {"round": 1, "task_id": "B", "name": "独立分析", "depends_on": [], "status": "done", "seconds": 48.7},
        ],
        "stages": [
            {"id": "stage_plan_1_", "agent": "Planner", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "label": "制定方案", "round": 1, "seconds": 22.8, "status": "done"},
            {"id": "stage_work_1_", "agent": "Investigator", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "label": "执行研究", "round": 1, "seconds": 49.8, "status": "done"},
        ],
        "evidence": [],
        "http_concurrency": discovery.summarize_http_concurrency(prog_a["call_telemetry"]),
    }
    (run_dir_a / "manifest.json").write_text(json.dumps(manifest_a, ensure_ascii=False, indent=2), encoding="utf-8")
    storage.add_message(
        conv_a["id"],
        "assistant",
        "任务未完成：模型输出已达到上限，本次回答不完整。",
        parts=[prog_a, {"id": "err_1", "type": "text", "text": "任务未完成：模型输出已达到上限，本次回答不完整。", "error": True}],
        metadata={"status": "error", "error": "模型输出已达到上限，本次回答不完整。"},
    )

    # Research Run B: Offline sanitized replay of F1 Round 2 (controlled small-model, 5 E1..E5, repeated E1 citation, BLOCKED)
    conv_b = storage.create_conversation(
        project_id=project_id,
        title="回放 · F1 二轮受控小模型复核受阻（脱敏离线）",
        workspace_mode="auto_discovery",
        workflow_mode="auto_pilot",
        execution_style="loop",
        metadata={
            "source_replication_run_id": rep_run_1["id"],
            "grounded_evidence_hashes": hashes,
            "controlled_small_model": True,
            "offline_replay": True,
        },
    )
    cwd_b = Path(conv_b["cwd"])
    (cwd_b / "evidence").mkdir(parents=True, exist_ok=True)
    for fname, raw in blobs.items():
        (cwd_b / "evidence" / fname).write_bytes(raw)
    run_dir_b = cwd_b / "runs" / "replay_r2_blocked"
    run_dir_b.mkdir(parents=True, exist_ok=True)

    ev_parts = []
    ev_manifest = []
    for idx, (fname, tool_name, tool_args) in enumerate(replication_research.CONTROLLED_TOOL_PLAN, 1):
        fpath = cwd_b / "evidence" / fname
        st = fpath.stat()
        eid = f"E{idx}"
        f_stamp = {"path": f"evidence/{fname}", "bytes": st.st_size, "modified_ns": st.st_mtime_ns}
        ev_parts.append(
            {
                "id": f"prepare_1_tool_{fname.replace('.', '_')}",
                "type": "tool",
                "name": tool_name,
                "stage": "prepare_1_",
                "status": "done",
                "evidence_id": eid,
                "round": 1,
                "input": tool_args,
                "output": f"read {fname} ok",
                "file": f_stamp,
            }
        )
        ev_manifest.append(
            {
                "id": eid,
                "round": 1,
                "tool": tool_name,
                "stage": "prepare_1_",
                "input": tool_args,
                "output": f"read {fname} ok",
                "file": f_stamp,
            }
        )

    reviews_b = [
        {
            "round": 1,
            "verdict": "BLOCKED",
            "evidence": ["E1"],
            "note": "CHECK 1: REVISE [E1]\nCHECK 2: BLOCKED [E1]\nCHECK 3: BLOCKED [E1]\nCHECK 4: BLOCKED [E1]\nVERDICT: BLOCKED",
            "checks": [
                {"item": replication_research.DEFAULT_CHECKLIST[0], "verdict": "REVISE", "evidence": ["E1"]},
                {"item": replication_research.DEFAULT_CHECKLIST[1], "verdict": "BLOCKED", "evidence": ["E1"]},
                {"item": replication_research.DEFAULT_CHECKLIST[2], "verdict": "BLOCKED", "evidence": ["E1"]},
                {"item": replication_research.DEFAULT_CHECKLIST[3], "verdict": "BLOCKED", "evidence": ["E1"]},
            ],
        }
    ]
    telemetry_b = [
        {"seq": 1, "round": 1, "phase": "plan", "role": "Planner", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "attempt": 1, "retries": 0, "t_start": 1.0, "t_end": 11.8, "duration_s": 10.8, "prompt_tokens": 674, "completion_tokens": 139, "finish_reason": "stop", "status": "ok"},
        {"seq": 2, "round": 1, "phase": "work", "role": "Worker:B", "task_id": "B", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "attempt": 1, "retries": 0, "t_start": 12.2, "t_end": 29.0, "duration_s": 16.8, "prompt_tokens": 604, "completion_tokens": 117, "finish_reason": "stop", "status": "ok"},
        {"seq": 3, "round": 1, "phase": "work", "role": "Worker:A", "task_id": "A", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "attempt": 1, "retries": 0, "t_start": 12.0, "t_end": 29.7, "duration_s": 17.7, "prompt_tokens": 606, "completion_tokens": 143, "finish_reason": "stop", "status": "ok"},
        {"seq": 4, "round": 1, "phase": "review", "role": "Reviewer", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "attempt": 1, "retries": 0, "t_start": 30.0, "t_end": 47.9, "duration_s": 17.9, "prompt_tokens": 1091, "completion_tokens": 236, "finish_reason": "stop", "status": "ok"},
        {"seq": 5, "round": 1, "phase": "deliver", "role": "Writer", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "attempt": 1, "retries": 0, "t_start": 48.0, "t_end": 68.2, "duration_s": 20.2, "prompt_tokens": 958, "completion_tokens": 363, "finish_reason": "stop", "status": "ok"},
    ]
    prog_b = {
        "type": "research_progress",
        "id": "research_progress",
        "mode": "discovery",
        "run_id": "replay_r2_blocked",
        "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf",
        "status": "partial",
        "phase": "done",
        "round": 1,
        "max_rounds": 2,
        "calls": 5,
        "max_calls": 12,
        "elapsed": 67.6,
        "updated": time.time(),
        "outcome": "blocked",
        "activity": "缺少必要材料或授权",
        "folder": "runs/replay_r2_blocked",
        "reviews": reviews_b,
        "controlled_small_model": True,
        "source_replication_run_id": rep_run_1["id"],
        "call_telemetry": telemetry_b,
    }
    manifest_b = {
        **prog_b,
        "reason": "缺少必要材料或授权",
        "tasks": [
            {"round": 1, "task_id": "A", "name": "原文与测量列边界分析员", "depends_on": [], "status": "done", "seconds": 17.8},
            {"round": 1, "task_id": "B", "name": "双路数值与敏感性核查员", "depends_on": [], "status": "done", "seconds": 17.1},
        ],
        "stages": [
            {"id": "stage_prepare_1_", "agent": "Researcher", "model": "本机只读工具", "label": "准备证据", "round": 1, "seconds": 0.46, "status": "done"},
            {"id": "stage_plan_1_", "agent": "Planner", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "label": "制定方案", "round": 1, "seconds": 10.9, "status": "done"},
            {"id": "stage_work_1_", "agent": "Investigator", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "label": "执行研究", "round": 1, "seconds": 17.9, "status": "done"},
            {"id": "stage_review_1_", "agent": "Reviewer", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "label": "独立复核", "round": 1, "seconds": 18.0, "status": "done"},
            {"id": "stage_deliver_1_", "agent": "Writer", "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf", "label": "汇总交付", "round": 1, "seconds": 20.3, "status": "done"},
        ],
        "evidence": ev_manifest,
        "http_concurrency": discovery.summarize_http_concurrency(telemetry_b),
    }
    (run_dir_b / "manifest.json").write_text(json.dumps(manifest_b, ensure_ascii=False, indent=2), encoding="utf-8")
    storage.add_message(
        conv_b["id"],
        "assistant",
        "**缺少必要材料或授权**\n\n保留 0.01% 舍入差异待原始 R 脚本核实。",
        parts=[*ev_parts, prog_b],
        metadata={"status": "partial"},
    )
    return {
        "rep_run_1": rep_run_1["id"],
        "rep_run_2": rep_run_2["id"],
        "conv_a": conv_a["id"],
        "conv_b": conv_b["id"],
        "cwd_b": str(cwd_b),
    }


def test_diagnose_run_covers_all_required_categories_and_f1_sanitized_replays():
    # 1. Gateway free-only model unavailable (replayed from sanitized F1 R1 manifest if present)
    if F1_R1_MANIFEST.is_file():
        r1_data = json.loads(F1_R1_MANIFEST.read_text(encoding="utf-8"))
        d_gw = research_diagnostics.diagnose_run({
            "status": "error",
            "phase": "plan",
            "error": (r1_data.get("primary_gateway_probe") or {}).get("reason", ""),
        })
        assert d_gw["code"] == "gateway_free_only_model_unavailable"
        assert d_gw["retryable"] is False

        d_trunc = research_diagnostics.diagnose_run({
            "status": r1_data["status"],
            "phase": "review",
            "call_telemetry": r1_data.get("raw_http_call_records") or [],
        })
        assert d_trunc["code"] == "output_truncated"
        assert d_trunc["domain"] == "model_protocol"

    if F1_R2_MANIFEST.is_file():
        r2_data = json.loads(F1_R2_MANIFEST.read_text(encoding="utf-8"))
        d_blk = research_diagnostics.diagnose_run({
            "status": r2_data["status"],
            "outcome": r2_data["outcome"],
            "phase": "done",
            "reviews": r2_data.get("reviews_summary") or [],
            "evidence": r2_data.get("evidence_records") or [],
        })
        assert d_blk["code"] == "review_not_passed"
        assert d_blk["domain"] == "scientific_evidence"

    # 2. 429 rate limit with Retry-After
    d_429 = research_diagnostics.diagnose_run({
        "status": "error",
        "phase": "work",
        "backoffs": [{"code": "429", "retry_after": 45, "phase": "work"}],
    })
    assert d_429["code"] == "rate_limited_429"
    assert d_429["retry_after_s"] == 45
    assert d_429["retryable"] is True

    # 3. Missing API key
    assert research_diagnostics.diagnose_run({"status": "needs_api_key"})["code"] == "missing_api_key"

    # 4. Connection timeout
    assert research_diagnostics.diagnose_run({"status": "error", "error": "httpx.ConnectTimeout timed out"})["code"] == "connection_timeout"

    # 5. Evidence missing or changed
    d_chg = research_diagnostics.diagnose_run({"status": "partial", "outcome": "changed", "tampered_files": ["evidence/results.json"]})
    assert d_chg["code"] == "evidence_missing_or_changed"

    # 6. Model format error
    assert research_diagnostics.diagnose_run({"status": "error", "plan_error": "主智能体规划未返回 JSON"})["code"] == "model_format_error"

    # 7. User stopped vs program error vs scientific failure
    d_stop = research_diagnostics.diagnose_run({"status": "stopped", "phase": "work"})
    assert d_stop["code"] == "user_stopped"
    assert d_stop["domain"] == "user_action"

    # 8. Numeric discrepancy
    assert research_diagnostics.diagnose_run({"verdict_status": "discrepancy_rounding_explained"})["code"] == "numeric_discrepancy"

    # 9. Passed & unknown fallback
    assert research_diagnostics.diagnose_run({"status": "completed", "outcome": "passed"})["code"] == "passed_verified"
    assert research_diagnostics.diagnose_run({"status": "error", "error": "mystery glitch"})["code"] == "unknown_state"


def test_replication_compare_direction_swap_zero_baseline_and_incomparable_negative_controls(monkeypatch):
    monkeypatch.setattr(doi_review, "available", lambda: False)
    with TestClient(main.app) as client:
        proj = storage.create_project("F2 方向交换与不可比测试")
        pid = proj["id"]
        r1 = client.post(f"/api/projects/{pid}/replications/run", json={"method": "example", "offline_cache": True, "sensitivity": True}).json()["run"]
        r2 = client.post(f"/api/projects/{pid}/replications/run", json={"method": "example", "offline_cache": True, "sensitivity": False}).json()["run"]

        # Modify a synthetic comparable run with distinct primary/check/rows & zero baseline to test signed swap
        rec_mod = copy.deepcopy(r2["record"])
        rec_mod["primary_calculation"]["value"] = 0.0
        rec_mod["independent_check"]["value"] = 0.0
        rec_mod["inputs_and_method"]["input_summary"]["used_rows"] = 330
        rec_mod["comparison_summary"]["delta_unrounded"] = -88.15
        saved_zero = storage.upsert_replication_run(
            run_id="rep_f2_zero",
            project_id=pid,
            conversation_id=r2["conversation_id"],
            assistant_message_id="m_zero",
            source_run_id="src_zero",
            method="example",
            effective_method="pca",
            status="blocked",
            offline_cache=True,
            paper_ref=r2["paper_ref"],
            paper_sha256=r2["paper_sha256"],
            data_ref=r2["data_ref"],
            data_sha256=r2["data_sha256"],
            folder=r2["folder"],
            run_folder=r2["run_folder"],
            record=rec_mod,
        )

        # Forward: zero (A) -> r1 (B)
        c_ab = client.post(f"/api/projects/{pid}/replications/compare", json={"run_id_a": saved_zero["id"], "run_id_b": r1["id"]})
        assert c_ab.status_code == 200
        d_ab = c_ab.json()
        assert d_ab["comparable"] is True
        assert d_ab["numeric_comparison"]["primary_relative_change"] is None  # zero baseline safe!
        assert d_ab["numeric_comparison"]["primary_diff"] > 88.0
        assert d_ab["numeric_comparison"]["used_rows_diff"] == 12
        assert any(ex["dimension"] == "敏感性参数" for ex in d_ab["inconsistency_explanations"])

        # Swapped: r1 (A) -> zero (B) flips all signed diffs cleanly!
        c_ba = client.post(f"/api/projects/{pid}/replications/compare", json={"run_id_a": r1["id"], "run_id_b": saved_zero["id"]})
        assert c_ba.status_code == 200
        d_ba = c_ba.json()
        assert abs(d_ba["numeric_comparison"]["primary_diff"] + d_ab["numeric_comparison"]["primary_diff"]) < 1e-12
        assert d_ba["numeric_comparison"]["used_rows_diff"] == -12
        assert abs(d_ba["numeric_comparison"]["delta_to_target_diff"] + d_ab["numeric_comparison"]["delta_to_target_diff"]) < 1e-12

        # Incomparable run (different method & missing data SHA-256) -> NO numeric diff, explicit gaps
        rec_inc = copy.deepcopy(r1["record"])
        rec_inc["inputs_and_method"]["effective_method"] = "pearson"
        rec_inc["inputs_and_method"]["metric_definition"] = "pearson_product_moment_r"
        rec_inc["inputs_and_method"]["data_sha256"] = ""
        saved_inc = storage.upsert_replication_run(
            run_id="rep_f2_incomp",
            project_id=pid,
            conversation_id=r1["conversation_id"],
            assistant_message_id="m_inc",
            source_run_id="src_inc",
            method="pearson",
            effective_method="pearson",
            status="blocked",
            offline_cache=False,
            paper_ref=r1["paper_ref"],
            paper_sha256=r1["paper_sha256"],
            data_ref="",
            data_sha256="",
            folder=r1["folder"],
            run_folder=r1["run_folder"],
            record=rec_inc,
        )
        c_inc = client.post(f"/api/projects/{pid}/replications/compare", json={"run_id_a": r1["id"], "run_id_b": saved_inc["id"]})
        assert c_inc.status_code == 200
        d_inc = c_inc.json()
        assert d_inc["comparable"] is False
        assert d_inc["numeric_comparison"] is None
        assert len(d_inc["incomparable_reasons"]) >= 2
        assert len(d_inc["metadata_gaps"]) >= 1


def test_research_runs_compare_evidence_traceback_security_and_tamper_detection(monkeypatch):
    monkeypatch.setattr(doi_review, "available", lambda: False)
    with TestClient(main.app) as client:
        proj_a = storage.create_project("F2 证据回看项目 A")
        proj_b = storage.create_project("F2 隔离项目 B")
        pid_a, pid_b = proj_a["id"], proj_b["id"]
        seeded = _seed_offline_replication_and_research(client, pid_a)

        # 1. List same-project research runs linked to rep_run_1
        ls = client.get(f"/api/projects/{pid_a}/research-runs?source_replication_run_id={seeded['rep_run_1']}")
        assert ls.status_code == 200
        runs = ls.json()["runs"]
        assert len(runs) == 2
        by_cid = {r["conversation_id"]: r for r in runs}
        assert by_cid[seeded["conv_a"]]["diagnosis"]["code"] == "output_truncated"
        assert by_cid[seeded["conv_b"]]["diagnosis"]["code"] == "review_not_passed"
        cov_b = by_cid[seeded["conv_b"]]["evidence_coverage"]
        assert cov_b["registered_count"] == 5
        assert cov_b["cited_ids"] == ["E1"]
        assert cov_b["repeated_single_citation"] is True
        assert set(cov_b["uncited_ids"]) == {"E2", "E3", "E4", "E5"}

        # 2. Multi-role research comparison (explicitly separated from numeric experiments)
        cmp_res = client.post(
            f"/api/projects/{pid_a}/research-runs/compare",
            json={"conversation_id_a": seeded["conv_a"], "conversation_id_b": seeded["conv_b"]},
        )
        assert cmp_res.status_code == 200
        cmp_body = cmp_res.json()
        assert cmp_body["kind"] == "multi_role_research_comparison"
        assert cmp_body["same_source_replication"] is True
        assert "不构成新的数值复算实验" in cmp_body["disclaimer"]
        assert cmp_body["run_a"]["diagnosis_code"] == "output_truncated"
        assert cmp_body["run_b"]["diagnosis_code"] == "review_not_passed"
        assert cmp_body["run_b"]["http_overlap_detected"] is True

        # 3. Inspect E1 -> live SHA-256 verified, anchors, review disagreements, repeated citation warning
        ev1 = client.get(f"/api/projects/{pid_a}/research-runs/{seeded['conv_b']}/evidence/E1")
        assert ev1.status_code == 200
        ev1_obj = ev1.json()["evidence"]
        assert ev1_obj["verification_status"] == "verified"
        assert ev1_obj["source_file"] == "evidence/audit_record.json"
        assert len(ev1_obj["citing_checks"]) == 4
        assert any("引用存在不等于语义成立" in g for g in ev1_obj["evidence_gaps"])

        # 4. Privacy-safe summary export matches UI state and contains zero secrets
        exp_md = client.get(f"/api/projects/{pid_a}/research-runs/{seeded['conv_b']}/verification-summary?format=md")
        exp_json = client.get(f"/api/projects/{pid_a}/research-runs/{seeded['conv_b']}/verification-summary?format=json")
        assert exp_md.status_code == 200 and "独立复核未通过" in exp_md.text
        assert exp_json.status_code == 200
        exp_data = exp_json.json()
        assert exp_data["diagnosis"]["code"] == "review_not_passed"
        assert exp_data["evidence_coverage"]["repeated_single_citation"] is True

        # 5. Cross-project isolation negative controls -> HTTP 404
        assert client.get(f"/api/projects/{pid_b}/research-runs/{seeded['conv_b']}").status_code == 404
        assert client.get(f"/api/projects/{pid_b}/research-runs/{seeded['conv_b']}/evidence/E1").status_code == 404
        assert client.post(
            f"/api/projects/{pid_b}/research-runs/compare",
            json={"conversation_id_a": seeded["conv_a"], "conversation_id_b": seeded["conv_b"]},
        ).status_code == 404

        # 6. Invalid evidence ID & forbidden path / traversal / symlink negative controls
        assert client.get(f"/api/projects/{pid_a}/research-runs/{seeded['conv_b']}/evidence/E99").status_code == 404
        assert client.get(f"/api/projects/{pid_a}/research-runs/{seeded['conv_b']}/evidence/bad_id").status_code == 400
        cwd_b = Path(seeded["cwd_b"])
        for forbidden in ("../config.json", "evidence/paper.pdf", "evidence/penguins.csv", "evidence/.env", "C:/Windows/win.ini"):
            with pytest.raises(PermissionError):
                research_diagnostics._validate_allowlisted_workspace_file(cwd_b, forbidden)

        # Symlink guard unit test (works on all Windows permission setups)
        orig_is_symlink = Path.is_symlink
        monkeypatch.setattr(Path, "is_symlink", lambda self: self.name == "audit_record.json")
        with pytest.raises(PermissionError, match="符号链接"):
            research_diagnostics._validate_allowlisted_workspace_file(cwd_b, "evidence/audit_record.json")
        monkeypatch.setattr(Path, "is_symlink", orig_is_symlink)

        # 7. Tampered & missing file live re-verification negative controls
        (cwd_b / "evidence" / "audit_record.json").write_text('{"tampered": true, "api_key": "sk-secret1234567890"}', encoding="utf-8")
        ev1_tampered = client.get(f"/api/projects/{pid_a}/research-runs/{seeded['conv_b']}/evidence/E1").json()["evidence"]
        assert ev1_tampered["verification_status"] == "changed"
        assert "sk-secret1234567890" not in ev1_tampered["excerpt"]

        (cwd_b / "evidence" / "diagnostics.json").unlink()
        ev3_missing = client.get(f"/api/projects/{pid_a}/research-runs/{seeded['conv_b']}/evidence/E3").json()["evidence"]
        assert ev3_missing["verification_status"] == "missing"

        # 8. Legacy unverified record (no file_stamp, no grounded_evidence_hashes) -> unverified_legacy
        conv_leg = storage.create_conversation(
            project_id=pid_a,
            title="旧版历史研究（无指纹）",
            workspace_mode="auto_discovery",
            metadata={},
        )
        (Path(conv_leg["cwd"]) / "evidence").mkdir(parents=True, exist_ok=True)
        (Path(conv_leg["cwd"]) / "evidence" / "audit_report.md").write_text("legacy report body", encoding="utf-8")
        storage.add_message(
            conv_leg["id"],
            "assistant",
            "legacy done",
            parts=[
                {"id": "t_leg", "type": "tool", "name": "read_file", "stage": "work_1_", "status": "done", "evidence_id": "E1", "round": 1, "input": {"path": "evidence/audit_report.md"}, "output": "legacy"},
                {"type": "research_progress", "id": "research_progress", "mode": "discovery", "run_id": "leg_r1", "model": "old-model", "status": "partial", "phase": "done", "round": 1, "max_rounds": 1, "calls": 2, "max_calls": 6, "elapsed": 5.0, "updated": time.time(), "outcome": "unverified", "activity": "未核实", "reviews": []},
            ],
            metadata={"status": "partial"},
        )
        resp_leg = client.get(f"/api/projects/{pid_a}/research-runs/{conv_leg['id']}/evidence/E1")
        assert resp_leg.status_code == 200, resp_leg.text
        ev_leg = resp_leg.json()["evidence"]
        assert ev_leg["verification_status"] == "unverified_legacy"
        assert "未核实" in ev_leg["verification_label"]


def test_f2b_units_percentage_points_pearson_bounds_and_zero_vs_empty_targets(monkeypatch):
    """F2b regression: % level vs 百分点 diff, Pearson [-1,1] bounds, empty vs 0 target, stale delta guard, real Pearson vs PCA."""
    import math
    from app.agents import replicate_stats as rstats

    monkeypatch.setattr(doi_review, "available", lambda: False)
    with TestClient(main.app) as client:
        proj = storage.create_project("F2b 单位、边界与零目标核验")
        pid = proj["id"]

        r_pca = client.post(
            f"/api/projects/{pid}/replications/run",
            json={"method": "example", "offline_cache": True, "sensitivity": True},
        ).json()["run"]

        # 1. Comparable PCA with non-zero difference -> level uses '%', diff uses '百分点', swap flips signs symmetrically
        rec_pca_b = copy.deepcopy(r_pca["record"])
        rec_pca_b["primary_calculation"]["value"] = 87.90679694372629
        rec_pca_b["independent_check"]["value"] = 87.90679694372629
        rec_pca_b["comparison_summary"]["delta_unrounded"] = 87.90679694372629 - 88.15
        saved_pca_b = storage.upsert_replication_run(
            run_id="rep_f2b_pca_shift",
            project_id=pid,
            conversation_id=r_pca["conversation_id"],
            assistant_message_id="m_pca_b",
            source_run_id="s_pca_b",
            method="example",
            effective_method="pca",
            status="blocked",
            offline_cache=True,
            paper_ref=r_pca["paper_ref"],
            paper_sha256=r_pca["paper_sha256"],
            data_ref=r_pca["data_ref"],
            data_sha256=r_pca["data_sha256"],
            folder=r_pca["folder"],
            run_folder=r_pca["run_folder"],
            record=rec_pca_b,
        )
        c_ab = client.post(f"/api/projects/{pid}/replications/compare", json={"run_id_a": r_pca["id"], "run_id_b": saved_pca_b["id"]}).json()
        assert c_ab["comparable"] is True
        assert c_ab["run_a"]["unit"] == "%" and c_ab["run_a"]["diff_unit"] == "百分点"
        assert c_ab["numeric_comparison"]["diff_unit"] == "百分点"
        assert abs(c_ab["numeric_comparison"]["primary_diff"] - (-0.25)) < 1e-9
        assert "百分点" in c_ab["summary"]
        c_ba = client.post(f"/api/projects/{pid}/replications/compare", json={"run_id_a": saved_pca_b["id"], "run_id_b": r_pca["id"]}).json()
        assert abs(c_ba["numeric_comparison"]["primary_diff"] - 0.25) < 1e-9
        assert abs(c_ba["numeric_comparison"]["delta_to_target_diff"] + c_ab["numeric_comparison"]["delta_to_target_diff"]) < 1e-9

        # 2. Real valid Pearson computed from penguins.csv (unitless, r in [-1, 1]) with numeric target 0 (VALID!)
        import hashlib
        from app.agents import replication as _rep_mod
        csv_path = _rep_mod._cache_dir() / "penguins.csv"
        raw_csv = csv_path.read_bytes()
        p_plan = {
            "method": "pearson",
            "columns": ["bill_length_mm", "bill_depth_mm"],
            "delimiter": ",",
            "sensitivity": False,
            "data_sha256": hashlib.sha256(raw_csv).hexdigest(),
        }
        p_real = rstats.compute(raw_csv, p_plan, check=False)
        p_chk = rstats.compute(raw_csv, p_plan, check=True)
        assert -1.0 <= p_real["value"] <= 1.0 and abs(p_real["value"] - p_chk["value"]) < 1e-12

        rec_p_zero_tgt = copy.deepcopy(r_pca["record"])
        rec_p_zero_tgt["inputs_and_method"]["effective_method"] = "pearson"
        rec_p_zero_tgt["inputs_and_method"]["metric_definition"] = "pearson_product_moment_r"
        rec_p_zero_tgt["inputs_and_method"]["metric_description"] = "双变量 Pearson 线性相关系数 r"
        rec_p_zero_tgt["inputs_and_method"]["columns"] = ["bill_length_mm", "bill_depth_mm"]
        rec_p_zero_tgt["inputs_and_method"]["input_summary"]["used_rows"] = p_real["used"]
        rec_p_zero_tgt["paper_target"]["target_value"] = "0"
        rec_p_zero_tgt["paper_target"]["precision_digits"] = 0
        rec_p_zero_tgt["paper_target"]["unit"] = "%"  # stale unit must be stripped for Pearson!
        rec_p_zero_tgt["primary_calculation"]["value"] = p_real["value"]
        rec_p_zero_tgt["independent_check"]["value"] = p_chk["value"]
        rec_p_zero_tgt["comparison_summary"]["delta_unrounded"] = None
        saved_p0 = storage.upsert_replication_run(
            run_id="rep_f2b_pearson_target0",
            project_id=pid,
            conversation_id=r_pca["conversation_id"],
            assistant_message_id="m_p0",
            source_run_id="s_p0",
            method="pearson",
            effective_method="pearson",
            status="blocked",
            offline_cache=True,
            paper_ref=r_pca["paper_ref"],
            paper_sha256=r_pca["paper_sha256"],
            data_ref=r_pca["data_ref"],
            data_sha256=r_pca["data_sha256"],
            folder=r_pca["folder"],
            run_folder=r_pca["run_folder"],
            record=rec_p_zero_tgt,
        )
        got_p0 = client.get(f"/api/projects/{pid}/replications/{saved_p0['id']}").json()["run"]
        assert got_p0["record"]["paper_target"]["unit"] == ""
        assert got_p0["record"]["paper_target"]["diff_unit"] == ""
        assert got_p0["record"]["paper_target"]["target_value"] == "0"
        assert got_p0["record"]["paper_target"]["target_numeric"] == 0.0
        assert abs(got_p0["record"]["comparison_summary"]["delta_unrounded"] - p_real["value"]) < 1e-12
        assert got_p0["value_integrity_issues"] == []

        # Compare Real PCA vs Real Valid Pearson -> incomparable (method differs), NO fake diff, valid Pearson displayed
        cmp_real_cross = client.post(f"/api/projects/{pid}/replications/compare", json={"run_id_a": r_pca["id"], "run_id_b": saved_p0["id"]}).json()
        assert cmp_real_cross["comparable"] is False
        assert cmp_real_cross["numeric_comparison"] is None
        assert abs(cmp_real_cross["run_b"]["primary_value"] - p_real["value"]) < 1e-12
        assert cmp_real_cross["run_b"]["unit"] == "" and cmp_real_cross["run_b"]["diff_unit"] == ""
        assert cmp_real_cross["run_b"]["target_value"] == "0"
        assert abs(cmp_real_cross["run_b"]["delta_to_target"] - p_real["value"]) < 1e-12

        # 3. Corrupted historical Pearson: out-of-range 88.156797 + empty target WITH stale cached delta +0.006797!
        rec_corrupt = copy.deepcopy(r_pca["record"])
        rec_corrupt["inputs_and_method"]["effective_method"] = "pearson"
        rec_corrupt["inputs_and_method"]["metric_definition"] = "pearson_product_moment_r"
        rec_corrupt["paper_target"]["target_value"] = ""
        rec_corrupt["paper_target"]["unit"] = ""
        # Keep stale PCA value 88.156797 and stale cached delta +0.006797 deliberately!
        saved_corrupt = storage.upsert_replication_run(
            run_id="rep_f2b_corrupt_pearson",
            project_id=pid,
            conversation_id=r_pca["conversation_id"],
            assistant_message_id="m_corrupt",
            source_run_id="s_corrupt",
            method="pearson",
            effective_method="pearson",
            status="blocked",
            offline_cache=False,
            paper_ref=r_pca["paper_ref"],
            paper_sha256=r_pca["paper_sha256"],
            data_ref=r_pca["data_ref"],
            data_sha256=r_pca["data_sha256"],
            folder=r_pca["folder"],
            run_folder=r_pca["run_folder"],
            record=rec_corrupt,
        )
        got_corrupt = client.get(f"/api/projects/{pid}/replications/{saved_corrupt['id']}").json()["run"]
        assert got_corrupt["record"]["primary_calculation"]["value"] is None
        assert got_corrupt["record"]["independent_check"]["value"] is None
        assert got_corrupt["record"]["comparison_summary"]["delta_unrounded"] is None
        assert len(got_corrupt["value_integrity_issues"]) >= 2
        assert got_corrupt["audit_pack_available"] is False
        # Audit pack export MUST reject corrupted out-of-range values!
        assert client.get(f"/api/projects/{pid}/replications/{saved_corrupt['id']}/audit-pack").status_code == 409
        # Compare MUST NOT display 88.156797 or stale +0.006797!
        cmp_corrupt = client.post(f"/api/projects/{pid}/replications/compare", json={"run_id_a": saved_p0["id"], "run_id_b": saved_corrupt["id"]}).json()
        assert cmp_corrupt["comparable"] is False
        assert cmp_corrupt["run_b"]["primary_value"] is None
        assert cmp_corrupt["run_b"]["delta_to_target"] is None
        assert any("屏蔽" in g for g in cmp_corrupt["metadata_gaps"])

        # 4. Non-finite (NaN / Inf) & missing values rejected cleanly by validator
        assert replication_audit._validate_metric_value("pearson", math.nan)[0] is None
        assert replication_audit._validate_metric_value("pearson", math.inf)[0] is None
        assert replication_audit._validate_metric_value("pearson", -1.5)[0] is None
        assert replication_audit._validate_metric_value("pca", 120.0)[0] is None
        assert replication_audit._validate_metric_value("pearson", -0.0)[0] == 0.0
        # Empty target report rendering never leaks stale delta
        md_report = replication_audit.render_audit_report_md(got_corrupt["record"])
        assert "未登记" in md_report and "0.006797" not in md_report
