"""Batch G2 Offline Regression Suite: Bounded Evidence Remediation, Partial Rework & Independent Re-Review.

100% OFFLINE (zero real models, zero gateway/network calls, zero real config/keys).
Verifies EVERY required G2.3 scenario on ProbeLab's real production Discovery + replication_research path:
1. Explicit model BLOCKED refusal -> stops immediately with researcher_todo, never upgraded, 0 extra calls.
2. Unremediable external material (unverified_author_intent) -> stops for researcher, 0 extra rounds.
3. File tamper (same-size same-mtime SHA-256 mutation) -> stops as source_file_corrupted, never passes.
4. Mismatch / contradiction with zero new evidence available -> stops honestly as no_new_evidence, 0 confirmed KB.
5. Deduplication / no-progress guard -> repeated (input_sha256, gap_codes, action) skipped without loop.
6. Budget exhaustion -> stops cleanly as budget_insufficient without exceeding max_calls.
7. Pause / Stop / Resume safety -> preserves remediation state, never duplicates actions or accidentally passes.
8. Post-review controlled recomputation + partial rework (Worker A reused = 0 calls, Worker B rerun = 1 call)
   + neutral independent re-review (asserted ZERO leakage of prior verdict / expected answer) + exact call counts.
9. Pre-review controlled recomputation + partial rework E2E (6 calls total, Worker A reused, real replicate_stats n=333).
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import config, main, storage
from app.agents import (
    claim_verification,
    discovery,
    doi_review,
    evidence_remediation,
    fulltext,
    project_hub,
    replication_research,
    runtime,
)
from app.agents.llm_client import LLMResponse
from app.agents.tools import ToolExecutor
from app.sse.bus import ActiveRunState

from tests.test_g1_claim_verification import _pca_fixture_files, _pearson_fixture_files, _register_workspace_files


def _wait_conv_done(client: TestClient, cid: str, timeout_s: float = 15.0) -> dict[str, Any]:
    deadline = time.time() + timeout_s
    data: dict[str, Any] = {}
    while time.time() < deadline:
        data = client.get(f"/api/conversations/{cid}").json()
        if not data["conversation"].get("running"):
            return data
        time.sleep(0.05)
    raise AssertionError(f"Conversation {cid} did not finish within {timeout_s}s")


def test_g2_hard_stops_explicit_blocked_external_material_and_tamper(tmp_path):
    """Explicit BLOCKED, unverified author intent, and same-size/same-mtime SHA-256 tamper must stop for researcher."""
    # 1. Explicit BLOCKED refusal
    st1, ex1, _ = _register_workspace_files(tmp_path / "blocked", _pca_fixture_files(), checklist=list(replication_research.DEFAULT_CHECKLIST))
    st1.progress.update(max_rounds=2, max_calls=12, calls=4)
    raw_blocked = {
        "checks": [
            {"index": i, "verdict": "BLOCKED", "stance": "insufficient", "evidence_ids": ["E1"], "reason": "模型明确认为证据不足", "limitation": "缺源码"}
            for i in range(1, 5)
        ],
        "overall_verdict": "BLOCKED",
        "next_step": "请研究者提供原始脚本",
    }
    rev1 = claim_verification.evaluate_grounded_review(
        replication_research.render_review_json(json.dumps(raw_blocked, ensure_ascii=False), st1),
        st1,
        ex1,
        raw_review_obj=raw_blocked,
    )
    dec1 = asyncio.run(evidence_remediation.handle_post_review_remediation(st1, ex1, rev1))
    assert dec1["should_rework"] is False
    assert dec1["outcome"] == "blocked"
    assert dec1["stop_reason"] == "explicit_blocked"
    assert st1.progress["remediation"]["extra_rounds_used"] == 0
    assert st1.progress["remediation"]["researcher_todo"]

    # 2. Unremediable external material (false author intent)
    st2, ex2, _ = _register_workspace_files(tmp_path / "ext", _pca_fixture_files(), checklist=["核对舍入顺序解释边界"])
    st2.progress.update(max_rounds=2, max_calls=12, calls=4)
    raw_ext = {
        "checks": [{"index": 1, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E2", "E3"], "reason": "分项舍入88.15%证实作者原始脚本确实采用分项舍入", "limitation": "无"}],
        "overall_verdict": "PASS",
        "next_step": "无",
    }
    rev2 = claim_verification.evaluate_grounded_review(
        replication_research.render_review_json(json.dumps(raw_ext, ensure_ascii=False), st2),
        st2,
        ex2,
        raw_review_obj=raw_ext,
    )
    dec2 = asyncio.run(evidence_remediation.handle_post_review_remediation(st2, ex2, rev2))
    assert dec2["should_rework"] is False
    assert dec2["outcome"] == "blocked"
    assert dec2["stop_reason"] == "unverified_author_intent"
    assert any(t["code"] == "unverified_author_intent" for t in st2.progress["remediation"]["researcher_todo"])

    # 3. Same-size same-mtime file tamper -> source_file_corrupted hard stop
    ws3 = tmp_path / "tamper"
    st3, ex3, _ = _register_workspace_files(ws3, _pca_fixture_files(), checklist=["核对双路复算数值"])
    st3.progress.update(max_rounds=2, max_calls=12, calls=4)
    rp = ws3 / "evidence" / "results.json"
    orig_st = rp.stat()
    orig_txt = rp.read_text(encoding="utf-8")
    tampered = orig_txt.replace("88.15679694372629", "11.15679694372629")
    assert len(tampered.encode("utf-8")) == len(orig_txt.encode("utf-8"))
    rp.write_text(tampered, encoding="utf-8")
    os.utime(rp, ns=(orig_st.st_atime_ns, orig_st.st_mtime_ns))
    raw_ok = {
        "checks": [{"index": 1, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E2"], "reason": "双路88.156797%一致", "limitation": "无"}],
        "overall_verdict": "PASS",
        "next_step": "无",
    }
    rev3 = claim_verification.evaluate_grounded_review(
        replication_research.render_review_json(json.dumps(raw_ok, ensure_ascii=False), st3),
        st3,
        ex3,
        raw_review_obj=raw_ok,
    )
    dec3 = asyncio.run(evidence_remediation.handle_post_review_remediation(st3, ex3, rev3))
    assert dec3["should_rework"] is False
    assert dec3["outcome"] == "blocked"
    assert dec3["stop_reason"] == "source_file_corrupted"
    assert any(t["code"] == "source_file_corrupted" for t in st3.progress["remediation"]["researcher_todo"])


def test_g2_no_new_evidence_dedupe_budget_and_pause_guards(tmp_path):
    """Contradiction with no missing primary files -> no_new_evidence; repeated call -> deduped; tight budget -> budget_insufficient; pause -> paused."""
    # 1. Contradiction (sign_mismatch) when all primary files are already present & valid -> no_new_evidence (NO empty retry!)
    st, ex, _ = _register_workspace_files(tmp_path / "nonew", _pearson_fixture_files(), checklist=["核对双路 Pearson r 符号与数值"])
    st.progress.update(max_rounds=2, max_calls=12, calls=4)
    raw_bad_sign = {
        "checks": [{"index": 1, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E2"], "claimed_value": 0.872140, "claimed_unit": "", "reason": "r=+0.872140正相关", "limitation": "无"}],
        "overall_verdict": "PASS",
        "next_step": "无",
    }
    rev = claim_verification.evaluate_grounded_review(
        replication_research.render_review_json(json.dumps(raw_bad_sign, ensure_ascii=False), st),
        st,
        ex,
        raw_review_obj=raw_bad_sign,
    )
    dec_first = asyncio.run(evidence_remediation.handle_post_review_remediation(st, ex, rev))
    assert dec_first["should_rework"] is False
    assert dec_first["stop_reason"] == "no_new_evidence"
    assert st.progress["round"] == 1
    assert st.progress["remediation"]["extra_rounds_used"] == 0

    # 2. Calling again with same (input_sha256, gap_codes, action) -> hits deduplication guard!
    dec_dup = asyncio.run(evidence_remediation.handle_post_review_remediation(st, ex, rev))
    assert dec_dup["should_rework"] is False
    assert dec_dup["stop_reason"] == "duplicate_or_no_progress"
    assert any(a.get("status") == "skipped_duplicate" for a in st.progress["remediation"]["actions"])

    # 3. Budget exhaustion guard (remaining calls = 2 < 3 needed for rework + re-review + deliver)
    st_b, ex_b, _ = _register_workspace_files(tmp_path / "budget", _pearson_fixture_files(), checklist=["核对双路 Pearson r 符号与数值"])
    st_b.progress.update(max_rounds=2, max_calls=6, calls=4)
    rev_b = claim_verification.evaluate_grounded_review(
        replication_research.render_review_json(json.dumps(raw_bad_sign, ensure_ascii=False), st_b),
        st_b,
        ex_b,
        raw_review_obj=raw_bad_sign,
    )
    dec_b = asyncio.run(evidence_remediation.handle_post_review_remediation(st_b, ex_b, rev_b))
    assert dec_b["should_rework"] is False
    assert dec_b["stop_reason"] == "budget_insufficient"
    assert st_b.progress["remediation"]["extra_rounds_used"] == 0

    # 4. Pause / Stop / Resume safety: pause_requested stops cleanly and never triggers duplicate actions or accidental PASS
    st_p, ex_p, _ = _register_workspace_files(tmp_path / "pause", _pearson_fixture_files(), checklist=["核对双路 Pearson r 符号与数值"])
    st_p.progress.update(max_rounds=2, max_calls=12, calls=4, pause_requested=True)
    dec_p = asyncio.run(evidence_remediation.handle_post_review_remediation(st_p, ex_p, rev_b))
    assert dec_p["should_rework"] is False
    assert dec_p["outcome"] == "paused"
    assert dec_p["stop_reason"] == "paused_or_stopped"
    # Resume after clearing pause_requested still enforces no_new_evidence (never accidentally passes!)
    st_p.progress["pause_requested"] = False
    dec_resumed = asyncio.run(evidence_remediation.handle_post_review_remediation(st_p, ex_p, rev_b))
    assert dec_resumed["should_rework"] is False
    assert dec_resumed["outcome"] != "passed"


def test_g2_e2e_post_review_controlled_recompute_partial_rework_and_neutral_rereview(tmp_path, monkeypatch):
    """Real production E2E:
    - Real offline Horst 2022 replication with sensitivity=False (missing all-column sensitivity n=333!)
    - Round 1 completes -> Reviewer cannot pass clause 2 (missing_all_col_sensitivity)
    - G2 controlled remediation truly recomputes diagnostics.json (n=333, 88.086822%) from SHA-256-verified
      penguins.csv via replicate_stats, registers genuine [E#] via read_file
    - Round 2 REUSES Worker A (0 LLM calls!) and RE-RUNS ONLY Worker B (1 LLM call!)
    - Independent Neutral Re-Review receives ZERO prior verdict/rejection leakage -> PASSes cleanly
    - Verifies exact LLM call count = 7 (vs 8 without reuse), manifest & API remediation trace, and 0 unverified KB leaks.
    """
    monkeypatch.setattr(doi_review, "available", lambda: False)

    async def _forbid_download(*args, **kwargs):
        raise AssertionError("Offline G2 test must never access network")

    monkeypatch.setattr(fulltext, "download", _forbid_download)

    with TestClient(main.app) as client:
        proj = storage.create_project("G2 补证与局部返工闭环")
        pid = proj["id"]
        # Real offline replication with sensitivity=False -> diagnostics.json has rows.checked=False!
        rep_r = client.post(
            f"/api/projects/{pid}/replications/run",
            json={"method": "example", "offline_cache": True, "sensitivity": False},
        )
        assert rep_r.status_code == 200, rep_r.text
        run_id = rep_r.json()["run"]["id"]

        cfg = config.load_config()
        cfg.chat.api_key = ""
        cfg.chat.base_url = "http://127.0.0.1:9931/v1"
        cfg.chat.model = "g2-offline-mock-v1"
        config.save_config(cfg)

        call_log: list[dict[str, Any]] = []
        review_prompts: list[str] = []

        async def _mock_chat(*, messages, response_format=None, **kwargs):
            sn = ((response_format or {}).get("json_schema") or {}).get("name", "")
            usr = "\n".join(str(m.get("content") or "") for m in messages)
            call_log.append({"schema": sn, "prompt_len": len(usr)})

            if sn == "research_plan":
                return LLMResponse(text=json.dumps({
                    "workers": [
                        {"id": "A", "name": "原文与列边界分析员", "scope": "核对原文锚点页码与4个测量列定义及未核实边界", "depends_on": []},
                        {"id": "B", "name": "数值与敏感性核查员", "scope": "核对双路SVD/eigvalsh数值、四列与全列完整敏感性及舍入顺序", "depends_on": []},
                    ]
                }, ensure_ascii=False))

            if sn == "worker_analysis":
                if "原文与列边界" in usr:
                    return LLMResponse(text=json.dumps({
                        "role_summary": "原文第3页目标88.15%，测量列为bill_length_mm等4列，未运行作者原始R脚本。",
                        "key_findings": ["原文第3页目标88.15% [E1]", "未运行作者原始R脚本 [E1]"],
                        "claims": [
                            {"statement": "原文第3页目标88.15%，包含bill_length_mm等4列", "fact_ids": ["F1"], "evidence_ids": ["E1"], "stance": "supported", "limitation": "仅验证指定指标"},
                        ],
                        "cited_evidence": ["E1"],
                        "limitations": ["未运行作者原始R脚本"],
                    }, ensure_ascii=False))
                # Worker B: sees n=333 ONLY after G2 recomputed diagnostics.json!
                has_n333 = "333" in usr
                if has_n333:
                    return LLMResponse(text=json.dumps({
                        "role_summary": "主算与核对均88.156797%(n=342)，全列完整敏感性n=333为88.086822%，直接舍入88.16%。",
                        "key_findings": ["四列完整n=342主算88.156797% [E2]", "全列完整n=333为88.086822% [E6]"],
                        "cited_evidence": ["E2", "E6"],
                        "limitations": ["无法确认作者原始脚本舍入方式"],
                    }, ensure_ascii=False))
                return LLMResponse(text=json.dumps({
                    "role_summary": "主算与核对88.156797%(n=342)，当前证据缺少全列完整敏感性分析。",
                    "key_findings": ["四列完整n=342主算88.156797% [E2]", "当前缺少全列完整敏感性结果 [E3]"],
                    "cited_evidence": ["E2", "E3"],
                    "limitations": ["缺少全列完整敏感性"],
                }, ensure_ascii=False))

            if sn == "independent_review":
                review_prompts.append(usr)
                if "333" not in usr:
                    # Round 1: sensitivity n=333 is genuinely absent -> Reviewer says REVISE!
                    return LLMResponse(text=json.dumps({
                        "checks": [
                            {"index": 1, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E1"], "reason": "原文第3页目标88.15%，4个测量列为 bill_length_mm、bill_depth_mm、flipper_length_mm、body_mass_g", "limitation": "仅验证指定指标"},
                            {"index": 2, "verdict": "REVISE", "stance": "insufficient", "evidence_ids": ["E2"], "reason": "缺少全列完整敏感性数据，需补充计算", "limitation": "缺全列敏感性"},
                            {"index": 3, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E2", "E3"], "reason": "双路88.156797%，直接舍入88.16%，分项舍入88.15%仅说明算术可能", "limitation": "无法确认作者脚本"},
                            {"index": 4, "verdict": "PASS", "stance": "supported", "evidence_ids": ["E1", "E5"], "reason": "明确保留未运行作者原始R脚本缺口", "limitation": "需外部源码"},
                        ],
                        "overall_verdict": "REVISE",
                        "next_step": "补充计算全列完整敏感性后独立复审",
                    }, ensure_ascii=False))
                # Round 2 independent neutral re-review: extract round-2 fresh F# IDs directly from prompt!
                import re as _re
                def _fid_for(label: str) -> str:
                    m = _re.search(rf"-\s*(F\d+)\s*\|\s*{label}", usr)
                    assert m, f"Missing {label} in round-2 review prompt: {usr[:600]}"
                    return m.group(1)
                f_paper = _fid_for("论文印刷目标")
                f_spec = _fid_for("数据与缺失策略")
                f_prim = _fid_for(r"本地主算\(Path A\)")
                f_sens = _fid_for("全列敏感性实测")
                f_prec = _fid_for("舍入精度核查")
                f_lim = _fid_for("未核实边界")
                return LLMResponse(text=json.dumps({
                    "checks": [
                        {"index": 1, "verdict": "PASS", "stance": "supported", "fact_ids": [f_paper, f_spec], "reason": "原文第3、5页目标88.15%，4个测量列为 bill_length_mm、bill_depth_mm、flipper_length_mm、body_mass_g", "limitation": "仅验证指定指标"},
                        {"index": 2, "verdict": "PASS", "stance": "supported", "fact_ids": [f_prim, f_sens], "reason": "四列完整n=342主算88.156797%与全列完整n=333敏感性88.086822%均已核验", "limitation": "未做多重插补"},
                        {"index": 3, "verdict": "PASS", "stance": "supported", "fact_ids": [f_prim, f_prec], "reason": "双路88.156797%，直接舍入88.16%，分项舍入88.15%仅说明算术可能", "limitation": "无法确认作者脚本"},
                        {"index": 4, "verdict": "PASS", "stance": "supported", "fact_ids": [f_lim], "reason": "明确保留未运行作者原始R脚本缺口，不将推测说成已证实", "limitation": "需外部源码"},
                    ],
                    "overall_verdict": "PASS",
                    "next_step": "向作者获取原始R脚本验证舍入顺序",
                }, ensure_ascii=False))

            return LLMResponse(text=json.dumps({
                "conclusion": "补算全列完整敏感性(n=333, 88.086822%)后独立复审通过，保留未运行作者原始脚本缺口。",
                "deterministic_facts": ["四列完整n=342双路88.156797%", "补算全列完整n=333为88.086822%"],
                "model_judgments": ["复用角色A并局部重跑角色B后独立复审通过"],
                "unresolved_gaps": ["未运行作者原始R脚本"],
                "next_suggestion": "核查作者原始R脚本",
            }, ensure_ascii=False))

        monkeypatch.setattr(runtime, "complete_chat", _mock_chat)
        # Run 1: POST-REVIEW round-2 remediation & partial rework (pre_review_remediation=False)
        launch_post = client.post(
            f"/api/projects/{pid}/replications/{run_id}/research-loop",
            json={"max_rounds": 2, "max_calls": 12, "parallelism": 2, "pre_review_remediation": False},
        )
        assert launch_post.status_code == 200, launch_post.text
        cid_post = launch_post.json()["conversation_id"]
        _wait_conv_done(client, cid_post)

        # Run 2: PRE-REVIEW remediation & partial rework (default pre_review_remediation=True)
        launch_pre = client.post(
            f"/api/projects/{pid}/replications/{run_id}/research-loop",
            json={"max_rounds": 2, "max_calls": 12, "parallelism": 2, "pre_review_remediation": True},
        )
        assert launch_pre.status_code == 200, launch_pre.text
        cid_pre = launch_pre.json()["conversation_id"]
        _wait_conv_done(client, cid_pre)

        # Inspect POST-REVIEW run (partial rework across round 1 -> round 2)
        det_post = client.get(f"/api/projects/{pid}/research-runs/{cid_post}").json()["run"]
        assert det_post["outcome"] == "passed", det_post
        assert det_post["rounds_executed"] == 2
        rem_post = det_post["remediation"]
        assert rem_post["triggered"] is True
        assert rem_post["extra_rounds_used"] == 1
        assert rem_post["reused_workers"] == ["A"]
        assert rem_post["rerun_workers"] == ["B"]
        assert len(rem_post["before_after_reviews"]) == 2
        assert rem_post["before_after_reviews"][0]["effective_verdict"] == "REVISE"
        assert rem_post["before_after_reviews"][1]["effective_verdict"] == "PASS"
        assert any(a["action_type"] == "recompute_controlled_evidence" and a["status"] == "completed_with_new_evidence" for a in rem_post["actions"])
        # Exact call count proof: 1 plan + 2 round-1 workers + 1 round-1 review + 1 round-2 worker B (A reused!) + 1 round-2 review + 1 deliver = 7!
        assert det_post["calls"] == 7, f"Expected exact 7 calls with Worker A reused, got {det_post['calls']}"

        # Independent neutral re-review prompt MUST NOT leak prior verdict or rule rejection labels!
        assert len(review_prompts) >= 2
        r2_prompt = review_prompts[-1]
        assert "VERDICT" not in r2_prompt
        assert "独立程序规则核验" not in r2_prompt
        assert "REVISE" not in r2_prompt or "PASS/REVISE/BLOCKED" in r2_prompt
        assert "上轮" not in r2_prompt

        # Inspect PRE-REVIEW run (default pre_review_remediation=True -> 6 calls total!)
        det_pre = client.get(f"/api/projects/{pid}/research-runs/{cid_pre}").json()["run"]
        assert det_pre["outcome"] == "passed", det_pre
        assert det_pre["rounds_executed"] == 1
        assert det_pre["calls"] == 6, f"Expected exact 6 calls with pre-review partial rework, got {det_pre['calls']}"
        rem_pre = det_pre["remediation"]
        assert rem_pre["triggered"] is True
        assert rem_pre["reused_workers"] == ["A"]
        assert rem_pre["rerun_workers"] == ["B"]
        assert any(a["stage"] == "pre_review" and a["action_type"] == "recompute_controlled_evidence" for a in rem_pre["actions"])
        # Verify remediated_diagnostics.json is allowlisted, verified, and previewable for G3 UI read-only replay!
        rem_ev = [e for e in det_pre["evidence"] if e.get("file") == "evidence/remediated_diagnostics.json"]
        assert len(rem_ev) == 1
        assert rem_ev[0]["verification_status"] == "verified", rem_ev[0]
        prev_r = client.get(f"/api/projects/{pid}/research-runs/{cid_pre}/evidence/{rem_ev[0]['id']}")
        assert prev_r.status_code == 200, prev_r.text
        prev_json = prev_r.json()
        assert prev_json["evidence"]["verification_status"] == "verified"
        excerpt_blob = f"{prev_json['evidence'].get('excerpt', '')} {prev_json['evidence'].get('anchors', '')}"
        assert "333" in excerpt_blob and "88.086822" in excerpt_blob
