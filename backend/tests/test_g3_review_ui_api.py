"""Batch G3 backend API tests: per-clause review fields, independent numeric check,
[E6] remediated_diagnostics.json live SHA-256 inspection, remediation/rework/prior_failures
trace, context_guard vs actual telemetry separation, legacy fallback, and portable allowlist.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import time
from pathlib import Path

import pytest

from app import storage
from app.agents import research_diagnostics

REPO_ROOT = Path(__file__).resolve().parents[2]


def _make_project_and_conv(tmp_path: Path, name: str = "G3 Project"):
    ws = tmp_path / f"ws_{name.replace(' ', '_')}"
    ws.mkdir(parents=True, exist_ok=True)
    proj = storage.create_project(name=name, cwd=str(ws), description="G3 isolated test")
    conv = storage.create_conversation(
        project_id=proj["id"],
        title="G3 复算关联研究",
        cwd=str(ws),
        metadata={"source_replication_run_id": "rep_test_g3_001", "controlled_small_model": True},
    )
    return proj, conv, ws


def _write_evidence_file(ws: Path, rel: str, content: str) -> dict:
    p = ws / rel
    p.parent.mkdir(parents=True, exist_ok=True)
    raw = content.encode("utf-8")
    p.write_bytes(raw)
    st = p.stat()
    return {
        "path": rel,
        "bytes": len(raw),
        "modified_ns": st.st_mtime_ns,
        "sha256": hashlib.sha256(raw).hexdigest(),
    }


def test_g3_detail_api_surfaces_clauses_numeric_check_remediation_e6_and_prior_failures(tmp_path):
    proj, conv, ws = _make_project_and_conv(tmp_path, "G3Full")
    ev1_meta = _write_evidence_file(
        ws,
        "evidence/audit_record.json",
        json.dumps(
            {
                "paper_target": {"paper_identifier": "Horst2022", "target_value": "88.15", "unit": "%", "anchor_pages": [3, 5]},
                "inputs_and_method": {"columns": ["bill_length_mm", "body_mass_g"]},
                "comparison_summary": {"discrepancy_explanation": "0.01 百分点舍入差异"},
            },
            ensure_ascii=False,
        ),
    )
    ev6_meta = _write_evidence_file(
        ws,
        "evidence/remediated_diagnostics.json",
        json.dumps(
            {
                "precision": {"direct": ["88.16"], "by_parts": ["88.15"], "parts_match": True},
                "rows": {"checked": True, "n": 333, "consistent": True, "value": 88.08682242, "delta_from_primary": -0.0699745},
                "remediation_origin": {
                    "source_replication_run_id": "rep_test_g3_001",
                    "data_sha256": "f204db2c753b0937caac3cb35258562c",
                    "calculator": "replicate_stats.compute+precision_audit+row_audit",
                },
            },
            ensure_ascii=False,
        ),
    )

    run_folder = "runs/g3run001"
    (ws / run_folder).mkdir(parents=True, exist_ok=True)
    manifest = {
        "run_id": "g3run001",
        "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf",
        "status": "partial",
        "outcome": "needs_review",
        "round": 1,
        "max_rounds": 1,
        "calls": 6,
        "max_calls": 8,
        "elapsed": 42.5,
        "incomplete": False,
        "task_completion": {"round": 1, "incomplete": False, "done_tasks": ["A", "B"], "failed_tasks": [], "missing_or_blocked_tasks": []},
        "fact_catalog": [
            {"fact_id": "F1", "evidence_id": "E1", "locator": "audit_record.json#paper_target @ page 3,5", "summary": "论文印刷目标 88.15%"},
            {"fact_id": "F26", "evidence_id": "E6", "locator": "remediated_diagnostics.json#rows", "summary": "全列完整敏感性 n=333，估计值=88.086822%"},
        ],
        "evidence": [
            {"id": "E1", "round": 1, "tool": "read_file", "stage": "prepare_1_", "file": ev1_meta},
            {"id": "E6", "round": 1, "tool": "read_file", "stage": "remediate_pre_1_", "file": ev6_meta},
        ],
        "tasks": [
            {"round": 1, "task_id": "A", "name": "核查原文锚点", "depends_on": [], "status": "done", "seconds": 10.2},
            {
                "round": 1,
                "task_id": "B",
                "name": "核查全列完整敏感性",
                "depends_on": [],
                "status": "done",
                "seconds": 12.4,
                "reworked": True,
                "rework_reason": "补证新增 [E6] 后局部返工",
                "prior_failures": [{"stage": "work_r1", "status": "error", "reason": "首次分析缺少全列完整敏感性"}],
            },
        ],
        "reviews": [
            {
                "round": 1,
                "verdict": "UNVERIFIED",
                "model_verdict": "PASS",
                "rule_verdict": "REJECTED",
                "evidence": ["E1", "E6"],
                "checks": [
                    {
                        "item": "核对全列完整敏感性结果与边界",
                        "verdict": "PASS",
                        "model_verdict": "PASS",
                        "model_judgment": "supported",
                        "rule_verdict": "PASS",
                        "evidence": ["E6"],
                        "fact_ids": ["F26"],
                        "model_fact_ids": ["F26"],
                        "mapped_evidence_ids": ["E6"],
                        "evidence_binding_mode": "mapped_from_fact_ids",
                        "locators": ["remediated_diagnostics.json#rows"],
                        "issues": [],
                        "independent_numeric_check": {
                            "overall_status": "consistent",
                            "overall_label": "相符",
                            "fields_checked": 1,
                            "fields_consistent": 1,
                            "fields_conflict": 0,
                            "fields_insufficient": 0,
                            "fields": [
                                {
                                    "target": "全列完整敏感性",
                                    "sample_policy": "complete_all_columns",
                                    "declared_n": 333,
                                    "observed_n": 333,
                                    "declared_value": 88.086822,
                                    "observed_value": 88.08682242,
                                    "difference": -4.2e-7,
                                    "declared_unit": "%",
                                    "observed_unit": "%",
                                    "source_evidence_id": "E6",
                                    "source_locator": "remediated_diagnostics.json#rows",
                                    "status": "consistent",
                                    "status_label": "相符",
                                }
                            ],
                        },
                    }
                ],
            }
        ],
        "claim_verification": {
            "checks": [
                {
                    "check_index": 1,
                    "statement": "全列完整敏感性 n=333，估计值=88.086822%",
                    "limitation": "未执行作者原始 R 脚本核实舍入顺序",
                    "model_stance": "supported",
                    "gaps": [],
                    "missing_dimensions": [],
                }
            ]
        },
        "remediation": {
            "triggered": True,
            "extra_rounds_used": 0,
            "max_extra_rounds": 1,
            "reused_workers": ["A"],
            "rerun_workers": ["B"],
            "stop_reason": "no_new_evidence",
            "actions": [
                {
                    "action_id": "REM1",
                    "stage": "pre_review",
                    "round": 1,
                    "gap_codes": ["missing_all_col_sensitivity"],
                    "before_evidence_ids": ["E1"],
                    "after_evidence_ids": ["E1", "E6"],
                    "added_evidence_ids": ["E6"],
                    "reused_workers": ["A"],
                    "rerun_workers": ["B"],
                    "detail": "独立重算全列完整敏感性并登记 [E6]",
                }
            ],
            "researcher_todo": [
                {
                    "code": "no_new_evidence",
                    "title": "受控只读范围内无新增独立证据",
                    "required_material": "请补充作者原始 R 脚本或人工复核",
                }
            ],
        },
        "context_guard": [
            {
                "phase": "review",
                "context_limit": 4096,
                "estimated_tokens_before": 1992,
                "estimated_tokens_after": 1992,
                "max_tokens": 600,
                "degraded": False,
                "degradation_steps": [],
            }
        ],
        "call_telemetry": [
            {
                "seq": 1,
                "round": 1,
                "phase": "review",
                "role": "review",
                "model": "qwen2.5-0.5b-instruct-q4_k_m.gguf",
                "prompt_tokens": 2105,
                "completion_tokens": 312,
                "finish_reason": "stop",
                "duration_s": 8.2,
                "status": "ok",
            }
        ],
    }
    (ws / run_folder / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False), encoding="utf-8")

    storage.add_message(
        conv["id"],
        "assistant",
        "G3 测试研究完成",
        parts=[
            {
                "type": "research_progress",
                "id": "research_progress",
                "run_id": "g3run001",
                "folder": run_folder,
                "status": "partial",
                "outcome": "needs_review",
                "source_replication_run_id": "rep_test_g3_001",
            }
        ],
        metadata={"model": "qwen2.5-0.5b-instruct-q4_k_m.gguf"},
    )

    detail = research_diagnostics.get_research_run_detail(proj["id"], conv["id"])
    assert detail["calls"] == 6
    assert detail["max_calls"] == 8
    assert detail["incomplete"] is False
    assert detail["remediation"]["triggered"] is True
    assert detail["remediation"]["rerun_workers"] == ["B"]
    assert detail["remediation"]["reused_workers"] == ["A"]
    assert len(detail["remediation"]["researcher_todo"]) == 1
    assert detail["context_guard"][0]["estimated_tokens_after"] == 1992
    assert detail["call_telemetry"][0]["prompt_tokens"] == 2105

    task_b = next(t for t in detail["tasks"] if t["task_id"] == "B")
    assert task_b["reworked"] is True
    assert len(task_b["prior_failures"]) == 1
    assert "敏感性" in task_b["prior_failures"][0]["reason"]

    chk = detail["reviews"][0]["checks"][0]
    assert chk["statement"] == "全列完整敏感性 n=333，估计值=88.086822%"
    assert "原始 R 脚本" in chk["limitation"]
    assert chk["model_stance"] == "supported"
    assert chk["fact_ids"] == ["F26"]
    assert chk["fact_details"][0]["fact_id"] == "F26"
    assert chk["mapped_evidence_ids"] == ["E6"]
    assert chk["independent_numeric_check"]["overall_status"] == "consistent"

    # Inspect [E6] live SHA-256 verification and Chinese summary
    e6_detail = research_diagnostics.inspect_research_evidence(proj["id"], conv["id"], "E6")
    assert e6_detail["verification_status"] == "verified"
    assert "n=333" in e6_detail["excerpt"]
    assert "88.086822" in e6_detail["excerpt"]
    assert e6_detail["citing_checks"][0]["fact_ids"] == ["F26"]

    # Export summary includes remediation & context_guard without leaking secrets
    fname, ctype, md_text = research_diagnostics.export_research_verification_summary(proj["id"], conv["id"], fmt="md")
    assert fname.endswith(".md")
    assert "补证与局部返工记录" in md_text
    assert "请补充作者原始 R 脚本" in md_text


def test_g3_legacy_record_graceful_fallback_and_cross_project_denied(tmp_path):
    proj_a, conv_a, _ws_a = _make_project_and_conv(tmp_path, "LegacyA")
    proj_b, _conv_b, _ws_b = _make_project_and_conv(tmp_path, "OtherB")

    storage.add_message(
        conv_a["id"],
        "assistant",
        "旧版无 manifest 记录",
        parts=[
            {
                "type": "research_progress",
                "id": "research_progress",
                "run_id": "legacy001",
                "status": "completed",
                "outcome": "needs_review",
                "source_replication_run_id": "rep_test_g3_001",
            }
        ],
    )

    detail = research_diagnostics.get_research_run_detail(proj_a["id"], conv_a["id"])
    assert detail["is_legacy_incomplete"] is True
    assert detail["remediation"] is None
    assert detail["context_guard"] == []
    assert detail["reviews"] == []

    # Cross-project access must be blocked
    with pytest.raises(LookupError):
        research_diagnostics.get_research_run_detail(proj_b["id"], conv_a["id"])


def test_g3_builder_hidden_imports_and_release_g_exclusion(tmp_path):
    script_path = REPO_ROOT / "scripts" / "build_portable_win.py"
    spec = importlib.util.spec_from_file_location("build_portable_win_g3", script_path)
    assert spec and spec.loader
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    assert "app.agents.claim_verification" in mod.HIDDEN_IMPORTS
    assert "app.agents.evidence_remediation" in mod.HIDDEN_IMPORTS
    assert "release-g2d" in mod.FORBIDDEN_PATH_TOKENS
    assert "release-g3" in mod.FORBIDDEN_PATH_TOKENS

    tree = tmp_path / "ProbeLab"
    (tree / "_internal" / "frontend" / "dist").mkdir(parents=True)
    (tree / "_internal" / "bundled_scripts").mkdir(parents=True)
    (tree / "ProbeLab.exe").write_bytes(b"MZ")
    (tree / "_internal" / "frontend" / "dist" / "index.html").write_text("<html></html>", encoding="utf-8")
    (tree / "_internal" / "bundled_scripts" / "replicate_stats.py").write_text("pass\n", encoding="utf-8")

    # Leaking a release-g3 artifact must fail audit
    bad_g3 = tree / "_internal" / "release-g3" / "leak.json"
    bad_g3.parent.mkdir(parents=True)
    bad_g3.write_text("{}", encoding="utf-8")
    with pytest.raises(RuntimeError, match="release-g3"):
        mod._audit_portable_tree(tree)
