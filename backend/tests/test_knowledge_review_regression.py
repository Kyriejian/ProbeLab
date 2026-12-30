"""Regression tests for Release Roadmap Batch A: Project Knowledge Evidence Review & Provenance."""
from __future__ import annotations

import io
import json
import sqlite3
import time
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import storage
from app.agents import harness, missions, paper_audit, project_hub
from app.agents.llm_client import LLMResponse
from app.main import app


def _create_project(client: TestClient, name: str) -> dict[str, Any]:
    resp = client.post("/api/projects", json={"name": name})
    assert resp.status_code == 200
    return resp.json()["project"]


def test_four_auto_sources_default_to_candidate_and_excluded_from_verified_surfaces(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Auto tool stdout, unselected brainstorm candidate, paper figure inference, and AI distill
    must default to candidate and stay excluded from verified stats, experiment completion,
    auto prompts, distill input, verified ledger, paper audit ground-truth, and default @-references.
    """
    with TestClient(app) as client:
        proj = _create_project(client, "BatchA Auto Sources")
        pid = proj["id"]
        proj_cwd = Path(proj["cwd"])

        # Source 1: Conversation tool stdout (run_python with numeric metrics)
        conv = client.post("/api/conversations", json={"project_id": pid, "title": "Python Metric Run"}).json()["conversation"]
        parts = [
            {
                "id": "t_py_ok",
                "type": "tool",
                "name": "run_python",
                "input": {"code": "print('AUC=0.9123, F1=0.8841')"},
                "output": "AUC=0.9123, F1=0.8841\nExit code: 0",
                "error": False,
            },
            {
                "id": "t_py_fail",
                "type": "tool",
                "name": "run_python",
                "input": {"code": "import missing_pkg"},
                "output": "ModuleNotFoundError: No module named 'missing_pkg'",
                "error": True,
            },
            {
                "id": "t_lit",
                "type": "sources",
                "result": {
                    "papers": [
                        {
                            "title": "Grounded Evidence Review Benchmark",
                            "authors": ["Jane Doe"],
                            "year": 2025,
                            "venue": "Nature",
                            "doi": "10.1038/s41586-025-00001-1",
                            "abstract": "Benchmark for verifiable scientific claims.",
                        }
                    ]
                },
            },
        ]
        storage.add_message(conv["id"], "assistant", "Done.", parts=parts)
        project_hub.metabolize_conversation_turn(
            project_id=pid,
            conversation_id=conv["id"],
            conversation_title=conv["title"],
            parts=parts,
        )

        # Source 2: Unselected high-Elo brainstorm direction (while selected stays method_decision active)
        bs_sess = {
            "id": "bs_auto_test_1",
            "project_id": pid,
            "title": "Catalyst Brainstorm",
            "selected_direction_id": "d_sel",
            "directions": [
                {
                    "id": "d_unsel_top",
                    "letter": "A",
                    "title": "Unselected High-Elo Hypothesis",
                    "hypothesis": "Top Elo unselected claim 91.23%.",
                    "method": "Sparse attention",
                    "elo": 1410,
                    "novelty": 9,
                    "feasibility": 8,
                    "literature_gap": "No baseline yet",
                },
                {
                    "id": "d_sel",
                    "letter": "B",
                    "title": "Selected Method Path",
                    "hypothesis": "Locked hypothesis.",
                    "method": "Equivariant message passing",
                    "elo": 1350,
                    "novelty": 8,
                    "feasibility": 9,
                    "literature_gap": "Needs 5-seed check",
                },
            ],
            "literature": [],
        }
        project_hub.metabolize_brainstorm_session(bs_sess)

        # Source 3: Paper figure automatic inference
        paper = client.post("/api/papers", json={"project_id": pid, "title": "Auto Figure Paper", "venue_id": "neurips_2026"}).json()["paper"]
        buf = io.BytesIO()
        Image.new("RGB", (320, 240), color=(30, 80, 140)).save(buf, format="PNG")
        fig = client.post(
            f"/api/papers/{paper['id']}/figures",
            files={"file": ("fig1.png", buf.getvalue(), "image/png")},
            data={"title": "Ab Initio Trend", "caption": "Inferred accuracy 94.77% without manual review."},
        ).json()["figure"]
        assert fig["id"]
        csv_resp = client.post(
            f"/api/papers/{paper['id']}/figures/{fig['id']}/data",
            files={"file": ("trend.csv", b"Model,Acc\nBase,88.1\nOurs,94.77\n", "text/csv")},
        )
        assert csv_resp.status_code == 200

        # Verify 6 auto-metabolized cards are ALL quarantined as candidates (zero auto-active pollution!)
        cand_res = client.get(f"/api/projects/{pid}/knowledge?status=candidate")
        assert cand_res.status_code == 200
        cand_cards = cand_res.json()["cards"]
        assert len(cand_cards) == 6
        cand_sources = {c["verification_source"] for c in cand_cards}
        assert cand_sources == {"auto_tool", "auto_literature", "auto_brainstorm", "auto_figure"}
        assert all(c["status"] == "candidate" and c["review_state"] == "pending" for c in cand_cards)

        active_res = client.get(f"/api/projects/{pid}/knowledge?status=active")
        assert active_res.status_code == 200
        assert active_res.json()["cards"] == []

        # Pipeline verified count = 0, candidate_total = 6, experiments stage MUST NOT be completed!
        pipe = client.get(f"/api/projects/{pid}/pipeline").json()["pipeline"]
        ks = pipe["knowledge_summary"]
        assert ks["verified_finding"] == 0
        assert ks["candidate_total"] == 6
        assert ks["rejected_total"] == 0
        exp_stage = next(s for s in pipe["stages"] if s["id"] == "experiments")
        assert exp_stage["status"] != "completed"

        # Auto prompt context, verified ledger, paper audit ground truth, and default @-references MUST exclude candidates!
        ctx = client.get(f"/api/projects/{pid}/knowledge/context?target=chat").json()["context"]
        for c in cand_cards:
            assert c["title"] not in ctx
        ledger = client.get(f"/api/projects/{pid}/knowledge/ledger").text
        for c in cand_cards:
            assert c["title"] not in ledger
        assert (proj_cwd / "knowledge_metabolism.md").is_file()
        disk_ledger = (proj_cwd / "knowledge_metabolism.md").read_text(encoding="utf-8")
        for c in cand_cards:
            assert c["title"] not in disk_ledger

        refs = client.get(f"/api/references/search?project_id={pid}&kind=knowledge").json()["items"]
        ref_uris = {r["uri"] for r in refs}
        for c in cand_cards:
            assert f"probelab://knowledge/{c['id']}" not in ref_uris

        paper_obj = storage.get_paper_project(paper["id"])
        assert paper_obj is not None
        _, gt_floats = paper_audit._collect_ground_truth_numbers(paper_obj, [])
        assert not any(abs(n - 0.9123) < 1e-4 for n in gt_floats)

        # Source 4: Seed 2 manual active cards so AI distill runs, then verify distill MUST NOT read candidate cards
        # in its prompt, must emit candidate synthesis, and must NOT prematurely supersede active cards!
        active_method = client.post(
            f"/api/projects/{pid}/knowledge",
            json={"card_type": "method_decision", "title": "Manual Method Baseline", "summary": "Approved baseline protocol."},
        ).json()["card"]
        client.post(
            f"/api/projects/{pid}/knowledge",
            json={"card_type": "literature_evidence", "title": "Manual Literature Anchor", "summary": "Verified benchmark reference."},
        )
        seen_prompts: list[str] = []

        async def _fake_distill(*, messages, **kwargs):
            seen_prompts.append("\n".join(str(m.get("content") or "") for m in messages))
            return LLMResponse(
                text=json.dumps(
                    {
                        "syntheses": [
                            {
                                "card_type": "verified_finding",
                                "title": "AI Distilled Candidate Claim",
                                "summary": "Synthesized claim 89.55% awaiting human review.",
                                "confidence": 0.91,
                                "tags": ["synthesis"],
                            }
                        ],
                        "superseded_ids": [active_method["id"]],
                        "brief": "Proposed candidate synthesis.",
                    }
                )
            )

        client.put(
            "/api/config",
            json={"chat": {"base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5"}, "privacy": {"mode": "shield"}},
        )
        monkeypatch.setattr(project_hub, "complete_chat", _fake_distill)
        distill_resp = client.post(f"/api/projects/{pid}/knowledge/distill", json={})
        assert distill_resp.status_code == 200
        assert seen_prompts
        # Unreviewed candidates must NOT have entered distill prompt input
        for c in cand_cards:
            assert c["title"] not in seen_prompts[0]
        # Original active evidence must NOT be prematurely superseded by pending synthesis!
        assert storage.get_knowledge_card(active_method["id"])["status"] == "active"
        assert distill_resp.json()["stats"]["superseded_ids"] == []
        # Synthesized finding must be candidate with verification_source=auto_distill
        all_cands = client.get(f"/api/projects/{pid}/knowledge?status=candidate").json()["cards"]
        distill_card = next((c for c in all_cands if c["title"] == "AI Distilled Candidate Claim"), None)
        assert distill_card is not None
        assert distill_card["status"] == "candidate"
        assert distill_card["review_state"] == "pending"
        assert distill_card["verification_source"] == "auto_distill"


def test_legacy_db_migration_reentrant_non_destructive_and_demotes_known_unreviewed_auto() -> None:
    """Opening an old DB preserves ID/source/body, demotes known unreviewed auto verified_findings to candidate,
    keeps manual and R6 Mission passes confirmed, and is idempotent across repeated init_db() calls."""
    with TestClient(app) as client:
        proj = _create_project(client, "Legacy Migration Proj")
        pid = proj["id"]

        # Simulate a legacy pre-Batch-A database by dropping/inserting rows with empty review_state
        now = time.time() - 3600
        with storage.get_conn() as conn:
            # 1. Legacy auto tool finding posing as active verified_finding
            conn.execute(
                """
                INSERT INTO knowledge_cards
                (id, project_id, card_type, title, summary, evidence, avoid_rule, doi_or_ref,
                 source_type, source_id, source_label, confidence, status, pinned,
                 tags_json, metrics_json, fingerprint, superseded_by, created_at, updated_at,
                 verification_source, review_state, reviewed_by, reviewed_at, review_note, review_history_json, revision)
                VALUES (?, ?, 'verified_finding', 'Legacy Auto Tool Finding', 'MAE=0.042', 'stdout raw', '', '',
                        'conversation', 'conv_old_1', '计算验证 · 旧会话', 0.85, 'active', 0,
                        '["auto-metabolized","run_python"]', '[0.042]', 'fp_leg_auto', '', ?, ?,
                        '', '', '', 0, '', '[]', 1)
                """,
                ("kc_leg_auto", pid, now, now),
            )
            # 2. Legacy manual verified_finding -> must stay active & confirmed
            conn.execute(
                """
                INSERT INTO knowledge_cards
                (id, project_id, card_type, title, summary, evidence, avoid_rule, doi_or_ref,
                 source_type, source_id, source_label, confidence, status, pinned,
                 tags_json, metrics_json, fingerprint, superseded_by, created_at, updated_at,
                 verification_source, review_state, reviewed_by, reviewed_at, review_note, review_history_json, revision)
                VALUES (?, ?, 'verified_finding', 'Legacy Manual Finding', 'Verified manually', 'lab notebook', '', '',
                        'manual', ?, '研究员手动沉淀', 0.95, 'active', 1,
                        '[]', '[]', 'fp_leg_man', '', ?, ?,
                        '', '', '', 0, '', '[]', 1)
                """,
                ("kc_leg_man", pid, pid, now, now),
            )
            # 3. Legacy R6 Mission blind-pass finding -> must stay active & confirmed
            conn.execute(
                """
                INSERT INTO knowledge_cards
                (id, project_id, card_type, title, summary, evidence, avoid_rule, doi_or_ref,
                 source_type, source_id, source_label, confidence, status, pinned,
                 tags_json, metrics_json, fingerprint, superseded_by, created_at, updated_at,
                 verification_source, review_state, reviewed_by, reviewed_at, review_note, review_history_json, revision)
                VALUES (?, ?, 'verified_finding', '冲刺验收通过：Legacy Mission', 'Blind pass', 'metrics.csv', '', '',
                        'conversation', 'conv_m1', 'Mission X (独立模型盲审)', 0.91, 'active', 0,
                        '["mission_passed","llm_blind","sprint_1"]', '[]', 'mission_sprint_pass:sp_1', '', ?, ?,
                        '', '', '', 0, '', '[]', 1)
                """,
                ("kc_leg_mis", pid, now, now),
            )

        # Run init_db() FIRST time
        storage.init_db()
        auto_after_1 = storage.get_knowledge_card("kc_leg_auto")
        man_after_1 = storage.get_knowledge_card("kc_leg_man")
        mis_after_1 = storage.get_knowledge_card("kc_leg_mis")

        assert auto_after_1 is not None
        assert auto_after_1["id"] == "kc_leg_auto"
        assert auto_after_1["summary"] == "MAE=0.042"
        assert auto_after_1["evidence"] == "stdout raw"
        assert auto_after_1["source_id"] == "conv_old_1"
        assert auto_after_1["status"] == "candidate"
        assert auto_after_1["review_state"] == "pending"
        assert auto_after_1["verification_source"] == "auto_tool"

        assert man_after_1["status"] == "active"
        assert man_after_1["review_state"] == "confirmed"
        assert man_after_1["verification_source"] == "manual_create"

        assert mis_after_1["status"] == "active"
        assert mis_after_1["review_state"] == "confirmed"
        assert mis_after_1["verification_source"] == "mission_llm_blind"

        # Confirm the migrated auto candidate via dedicated review
        rev = client.post(
            f"/api/projects/{pid}/knowledge/kc_leg_auto/review",
            json={"decision": "confirm", "reason": "已复查旧实验原始日志确认一致"},
        )
        assert rev.status_code == 200
        assert rev.json()["card"]["status"] == "active"
        assert rev.json()["card"]["review_state"] == "confirmed"

        # Run init_db() SECOND time -> must be re-entrant and NOT revert confirmed decision!
        storage.init_db()
        auto_after_2 = storage.get_knowledge_card("kc_leg_auto")
        assert auto_after_2["status"] == "active"
        assert auto_after_2["review_state"] == "confirmed"
        assert len(auto_after_2["review_history"]) == 1


def test_review_guards_anti_bypass_cross_project_stale_duplicate_and_recollection() -> None:
    """Verify PATCH cannot bypass review, cross-project is 404, empty reason is 400,
    duplicate/stale review is 409 without side effects, and recollection cannot resurrect rejected
    or overwrite human verdict/evidence."""
    with TestClient(app) as client:
        proj_a = _create_project(client, "Review Guard A")
        proj_b = _create_project(client, "Review Guard B")
        pid_a, pid_b = proj_a["id"], proj_b["id"]

        conv = client.post("/api/conversations", json={"project_id": pid_a, "title": "Guard Run"}).json()["conversation"]
        parts = [
            {
                "id": "t_ok",
                "type": "tool",
                "name": "run_python",
                "input": {"code": "print('RMSE=0.1234')"},
                "output": "RMSE=0.1234\nExit code: 0",
                "error": False,
            }
        ]
        storage.add_message(conv["id"], "assistant", "Output ready.", parts=parts)
        project_hub.metabolize_conversation_turn(
            project_id=pid_a, conversation_id=conv["id"], conversation_title=conv["title"], parts=parts
        )
        cand = client.get(f"/api/projects/{pid_a}/knowledge?status=candidate").json()["cards"][0]
        cid = cand["id"]
        orig_rev = cand["revision"]

        # 1. Generic PATCH cannot activate candidate, reject candidate, or pin candidate
        assert client.patch(f"/api/projects/{pid_a}/knowledge/{cid}", json={"status": "active"}).status_code == 409
        assert client.patch(f"/api/projects/{pid_a}/knowledge/{cid}", json={"status": "rejected"}).status_code == 409
        assert client.patch(f"/api/projects/{pid_a}/knowledge/{cid}", json={"pinned": True}).status_code == 409

        # 2. Archiving an unreviewed candidate and restoring via PATCH cannot bypass review
        arch = client.patch(f"/api/projects/{pid_a}/knowledge/{cid}", json={"status": "superseded"})
        assert arch.status_code == 200
        assert client.patch(f"/api/projects/{pid_a}/knowledge/{cid}", json={"status": "active"}).status_code == 409
        # Restore test setup back by using a fresh candidate from a second run or reviewing the superseded one
        # First test changing method_decision -> verified_finding via PATCH is blocked (409)
        method_card = client.post(
            f"/api/projects/{pid_a}/knowledge",
            json={"card_type": "method_decision", "title": "Normal Method", "summary": "Use GroupNorm"},
        ).json()["card"]
        assert client.patch(
            f"/api/projects/{pid_a}/knowledge/{method_card['id']}", json={"card_type": "verified_finding"}
        ).status_code == 409

        # 3. Cross-project review & patch rejected with 404
        assert client.post(
            f"/api/projects/{pid_b}/knowledge/{cid}/review",
            json={"decision": "confirm", "reason": "跨项目越权"},
        ).status_code == 404
        assert client.patch(
            f"/api/projects/{pid_b}/knowledge/{cid}", json={"title": "跨项目篡改"}
        ).status_code == 404

        # 4. Review without reason or evidence_note rejected with 400
        assert client.post(
            f"/api/projects/{pid_a}/knowledge/{cid}/review",
            json={"decision": "reject", "reason": "   ", "evidence_note": ""},
        ).status_code == 400

        # 5. Stale expected_revision rejected with 409 (since archive bumped revision)
        assert client.post(
            f"/api/projects/{pid_a}/knowledge/{cid}/review",
            json={"decision": "reject", "reason": "过期页面提交", "expected_revision": orig_rev},
        ).status_code == 409

        # 6. Valid rejection records reason, actor, timestamp, history; duplicate reject -> 409 with no extra history
        cur_card = storage.get_knowledge_card(cid)
        rej = client.post(
            f"/api/projects/{pid_a}/knowledge/{cid}/review",
            json={
                "decision": "reject",
                "reason": "未做多种子复算且样本量不足",
                "evidence_note": "仅单次运行 stdout",
                "expected_revision": cur_card["revision"],
            },
        )
        assert rej.status_code == 200
        rej_card = rej.json()["card"]
        assert rej_card["status"] == "rejected"
        assert rej_card["review_state"] == "rejected"
        assert rej_card["reviewed_by"] == "researcher"
        assert rej_card["reviewed_at"] > 0
        assert len(rej_card["review_history"]) == 1

        # Duplicate reject -> 409, history length stays 1
        dup_rej = client.post(
            f"/api/projects/{pid_a}/knowledge/{cid}/review",
            json={"decision": "reject", "reason": "重复驳回"},
        )
        assert dup_rej.status_code == 409
        assert len(storage.get_knowledge_card(cid)["review_history"]) == 1

        # Generic PATCH cannot revive rejected card to active
        assert client.patch(f"/api/projects/{pid_a}/knowledge/{cid}", json={"status": "active"}).status_code == 409

        # 7. Repeated automatic recollection MUST NOT resurrect rejected card or overwrite human verdict/evidence!
        project_hub.metabolize_conversation_turn(
            project_id=pid_a, conversation_id=conv["id"], conversation_title=conv["title"], parts=parts
        )
        after_recollect = storage.get_knowledge_card(cid)
        assert after_recollect["status"] == "rejected"
        assert after_recollect["review_state"] == "rejected"
        assert after_recollect["review_note"] == "未做多种子复算且样本量不足"
        assert len(after_recollect["review_history"]) == 1

        # 8. Confirm via dedicated review (overturning rejection with new evidence), then recollect must not overwrite verdict
        conf = client.post(
            f"/api/projects/{pid_a}/knowledge/{cid}/review",
            json={
                "decision": "confirm",
                "reason": "已补充 3 组种子复核原始 CSV 一致",
                "evidence_note": "seed42/43/44 均稳定在 0.1234",
                "expected_revision": after_recollect["revision"],
            },
        )
        assert conf.status_code == 200
        conf_card = conf.json()["card"]
        assert conf_card["status"] == "active"
        assert conf_card["review_state"] == "confirmed"
        assert conf_card["verification_source"] == "manual_review"
        assert len(conf_card["review_history"]) == 2
        assert conf_card["source_nav"]["can_jump"] is True
        assert conf_card["source_nav"]["kind"] == "conversation"
        assert conf_card["source_nav"]["target_id"] == conv["id"]

        # Duplicate confirm -> 409, history stays 2
        assert client.post(
            f"/api/projects/{pid_a}/knowledge/{cid}/review",
            json={"decision": "confirm", "reason": "重复确认"},
        ).status_code == 409
        assert len(storage.get_knowledge_card(cid)["review_history"]) == 2

        # Re-metabolizing must not downgrade or overwrite human-confirmed card
        project_hub.metabolize_conversation_turn(
            project_id=pid_a, conversation_id=conv["id"], conversation_title=conv["title"], parts=parts
        )
        post_re = storage.get_knowledge_card(cid)
        assert post_re["status"] == "active"
        assert post_re["review_state"] == "confirmed"
        assert post_re["verification_source"] == "manual_review"
        assert post_re["review_note"] == "已补充 3 组种子复核原始 CSV 一致"


def test_manual_and_mission_verified_paths_remain_confirmed_and_drive_experiment_completion(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Manual researcher findings and R6 Mission verified passes stay active/confirmed and count toward completion."""
    with TestClient(app) as client:
        proj = _create_project(client, "Manual and Mission Confirmed")
        pid = proj["id"]

        # 1. Manual finding created by researcher -> immediately active & confirmed
        m_card = client.post(
            f"/api/projects/{pid}/knowledge",
            json={
                "card_type": "verified_finding",
                "title": "Manual Confirmed Finding 1",
                "summary": "Confirmed MAE = 0.015 across 5 folds.",
                "evidence": "results/fold5.csv",
            },
        ).json()["card"]
        assert m_card["status"] == "active"
        assert m_card["review_state"] == "confirmed"
        assert m_card["verification_source"] == "manual_create"
        assert m_card["source_nav"]["can_jump"] is False
        assert m_card["source_nav"]["reason"]

        # 2. R6 Mission blind-review pass -> immediately active & confirmed with mission_llm_blind source
        client.put(
            "/api/config",
            json={"chat": {"base_url": "https://api.openai.com/v1", "api_key": "sk-mock", "model": "mock-eval"}},
        )
        mission = client.post(
            "/api/missions",
            json={"project_id": pid, "title": "Verified Sprint Mission", "template": "custom"},
        ).json()["mission"]
        s1 = mission["sprints"][0]
        client.put(
            f"/api/missions/sprints/{s1['id']}/contract",
            json={
                "status": "agreed",
                "criteria": [
                    {"id": "c1", "label": "指标", "check": "汇报 MAE", "threshold": "含数值", "required": True}
                ],
            },
        )
        async def _sim_mission_turn(*, conversation_id: str, user_text: str, **kwargs):
            u_msg = storage.add_message(conversation_id, "user", user_text)
            a_msg = storage.add_message(
                conversation_id,
                "assistant",
                "MAE = 0.017 ± 0.001, p = 0.002",
                metadata={"status": "completed"},
            )
            return {"user_message": u_msg, "assistant_message": a_msg, "run_id": "sim_mission_a1"}

        monkeypatch.setattr(missions, "execute_conversation_turn", _sim_mission_turn)
        run_r = client.post(f"/api/missions/sprints/{s1['id']}/run", json={})
        assert run_r.status_code == 200

        async def _good_eval(**kwargs):
            return SimpleNamespace(
                text=json.dumps(
                    {
                        "grades": [
                            {"criterion_id": "c1", "label": "指标", "score": 9.1, "passed": True, "evidence": "MAE=0.017±0.001", "critique": "达标"}
                        ],
                        "overall_passed": True,
                        "feedback_summary": "独立盲审确认通过。",
                    }
                )
            )

        monkeypatch.setattr(missions, "complete_chat", _good_eval)
        ev = client.post(f"/api/missions/sprints/{s1['id']}/evaluate", json={})
        assert ev.status_code == 200 and ev.json()["evaluation"]["overall_passed"] is True

        active_findings = client.get(f"/api/projects/{pid}/knowledge?card_type=verified_finding&status=active").json()["cards"]
        assert len(active_findings) == 2
        mis_card = next(c for c in active_findings if "冲刺验收通过" in c["title"])
        assert mis_card["review_state"] == "confirmed"
        assert mis_card["verification_source"] == "mission_llm_blind"
        assert mis_card["source_nav"]["can_jump"] is True
        assert mis_card["source_nav"]["kind"] == "conversation"

        # With 2 confirmed findings, experiments stage completes and both appear in context & ledger
        pipe = client.get(f"/api/projects/{pid}/pipeline").json()["pipeline"]
        assert pipe["knowledge_summary"]["verified_finding"] == 2
        exp_stage = next(s for s in pipe["stages"] if s["id"] == "experiments")
        assert exp_stage["status"] == "completed"
        ctx = client.get(f"/api/projects/{pid}/knowledge/context?target=chat").json()["context"]
        assert "Manual Confirmed Finding 1" in ctx
        assert "冲刺验收通过" in ctx


def test_legacy_sqlite_without_review_columns_migrates_cleanly_twice(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Opening an actual pre-Batch-A SQLite DB lacking the new columns must migrate cleanly and idempotently."""
    old_db = tmp_path / "legacy_old.db"
    now = time.time() - 7200
    with sqlite3.connect(old_db) as conn:
        conn.executescript(
            """
            CREATE TABLE projects (
                id TEXT PRIMARY KEY,
                name TEXT NOT NULL,
                cwd TEXT NOT NULL,
                description TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL
            );
            CREATE TABLE knowledge_cards (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL DEFAULT 'default',
                card_type TEXT NOT NULL DEFAULT 'verified_finding',
                title TEXT NOT NULL,
                summary TEXT NOT NULL DEFAULT '',
                evidence TEXT NOT NULL DEFAULT '',
                avoid_rule TEXT NOT NULL DEFAULT '',
                doi_or_ref TEXT NOT NULL DEFAULT '',
                source_type TEXT NOT NULL DEFAULT 'manual',
                source_id TEXT NOT NULL DEFAULT '',
                source_label TEXT NOT NULL DEFAULT '',
                confidence REAL NOT NULL DEFAULT 0.8,
                status TEXT NOT NULL DEFAULT 'active',
                pinned INTEGER NOT NULL DEFAULT 0,
                tags_json TEXT NOT NULL DEFAULT '[]',
                metrics_json TEXT NOT NULL DEFAULT '[]',
                fingerprint TEXT NOT NULL DEFAULT '',
                superseded_by TEXT NOT NULL DEFAULT '',
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            );
            """
        )
        conn.execute(
            "INSERT INTO projects (id, name, cwd, description, created_at) VALUES (?, ?, ?, '', ?)",
            ("p_old", "Old Project", str(tmp_path / "old_ws"), now),
        )
        conn.execute(
            """
            INSERT INTO knowledge_cards VALUES
            ('kc_old_fig', 'p_old', 'verified_finding', 'Old Fig Finding', 'Old summary', 'Old fig evidence', '', 'fig:1',
             'paper_figure', 'pap_old_1', '论文图件 · 旧论文', 0.9, 'active', 0, '["paper-figure"]', '[0.95]', 'fp_old_fig', '', ?, ?),
            ('kc_old_lit', 'p_old', 'literature_evidence', 'Old Paper Ref', 'Abstract', 'Authors', '', '10.1000/old',
             'literature_search', 'conv_old_2', '文献检索', 0.85, 'active', 0, '["literature"]', '[]', 'fp_old_lit', '', ?, ?)
            """,
            (now, now, now, now),
        )

    monkeypatch.setattr(storage, "DB_PATH", old_db)
    storage.init_db()
    fig_1 = storage.get_knowledge_card("kc_old_fig")
    lit_1 = storage.get_knowledge_card("kc_old_lit")
    assert fig_1 is not None and fig_1["id"] == "kc_old_fig"
    assert fig_1["summary"] == "Old summary" and fig_1["evidence"] == "Old fig evidence"
    assert fig_1["source_type"] == "paper_figure" and fig_1["source_id"] == "pap_old_1"
    assert fig_1["status"] == "candidate"
    assert fig_1["review_state"] == "pending"
    assert fig_1["verification_source"] == "auto_figure"
    assert lit_1 is not None and lit_1["status"] == "active" and lit_1["review_state"] == "not_required"

    # Re-run init_db() a second time -> completely idempotent
    storage.init_db()
    fig_2 = storage.get_knowledge_card("kc_old_fig")
    assert fig_2 == fig_1
