"""Round 1 Track 1A regression tests: honesty (no fake fallbacks), image privacy firewall,
strict knowledge curation gating, and removal of developer-machine coupling / .local mailto.
"""
from __future__ import annotations

import asyncio
import inspect
import json
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app import config, storage
from app.agents import (
    brainstorm,
    council,
    exploration,
    lab_workers,
    paper_audit,
    privacy,
    project_hub,
)
from app.agents.llm_client import LLMResponse
from app.config import ModelProfile, PrivacyConfig, PrivacyTermRule
from app.main import app
from app.media import image_queue


def _new_project(client: TestClient, name: str) -> dict[str, Any]:
    resp = client.post("/api/projects", json={"name": name})
    assert resp.status_code == 200
    return resp.json()["project"]


def _seed_cloud_no_key(client: TestClient) -> dict[str, Any]:
    orig = client.get("/api/config").json()["config"]
    client.put(
        "/api/config",
        json={
            "chat": {
                "provider_type": "openai",
                "base_url": "https://api.openai.com/v1",
                "api_key": "",
                "model": "gpt-4o",
            },
            "model_pool": [],
            "privacy": {"mode": "shield"},
        },
    )
    return orig


def _seed_brainstorm_in_db(project_id: str) -> dict[str, Any]:
    sess = {
        "id": "bs_seed_honesty_1",
        "project_id": project_id,
        "title": "Seeded Catalyst Ideation",
        "topic": "Solid-state electrolyte dendrite suppression",
        "discipline": "Materials",
        "lens": "multi_angle",
        "stage": "diverge",
        "selected_direction_id": "",
        "directions": [
            {
                "id": "dir_a",
                "letter": "A",
                "title": "Initial Hypothesis A",
                "angle": "Mechanism",
                "hypothesis": "Surface fluorine grading reduces local current density.",
                "method": "EIS and symmetric cell cycling.",
                "literature_gap": "Limited operando XRD checks.",
                "critique": "",
                "next_step": "Run symmetric cell test.",
                "novelty": 7,
                "feasibility": 7,
                "impact": 7,
                "elo": 1200,
                "evolved_from": [],
            },
            {
                "id": "dir_b",
                "letter": "B",
                "title": "Initial Hypothesis B",
                "angle": "Data",
                "hypothesis": "Active learning finds optimal dopant ratio faster.",
                "method": "Bayesian optimization over DFT barriers.",
                "literature_gap": "Few negative results reported.",
                "critique": "",
                "next_step": "Prepare initial 20 DFT points.",
                "novelty": 7,
                "feasibility": 8,
                "impact": 7,
                "elo": 1205,
                "evolved_from": [],
            },
        ],
        "literature": [],
        "messages": [],
        "document_md": "# Seeded\n",
        "created_at": 1.0,
        "updated_at": 1.0,
    }
    return brainstorm._save_session(sess)


def test_brainstorm_no_fake_fallbacks_or_elo_and_explicit_grounding_errors(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert brainstorm.CritiqueReq().ground_literature is True
    assert not hasattr(brainstorm, "_fallback_directions")

    # _fetch_grounding_papers must expose errors rather than swallowing silently
    async def _boom_search(*args, **kwargs):
        raise RuntimeError("network offline")

    monkeypatch.setattr(brainstorm.literature, "search", _boom_search)
    papers, g_status, g_warn = asyncio.run(brainstorm._fetch_grounding_papers("perovskite stability"))
    assert papers == []
    assert g_status == "error"
    assert "network offline" in g_warn

    with TestClient(app) as client:
        orig = _seed_cloud_no_key(client)
        try:
            proj = _new_project(client, "R1 Brainstorm Honesty")
            pid = proj["id"]

            # 1. Create without API key -> requires_model=True, directions=[], zero DB rows
            r_create = client.post(
                "/api/brainstorm",
                json={
                    "project_id": pid,
                    "topic": "Li-ion cathode thermal runaway",
                    "discipline": "Materials",
                    "ground_literature": False,
                },
            )
            assert r_create.status_code == 200
            sess = r_create.json()["session"]
            assert r_create.json()["used_model"] is False
            assert sess["requires_model"] is True
            assert sess["directions"] == []
            assert sess["model_error"]
            assert brainstorm.list_sessions(project_id=pid) == []

            # 2. Create with invalid JSON from model -> still honest requires_model, zero fake Elo written
            client.put("/api/config", json={"chat": {"api_key": "sk-mock", "base_url": "https://api.openai.com/v1"}})

            async def _bad_json(*args, **kwargs):
                return LLMResponse(text="not valid json at all")

            monkeypatch.setattr(brainstorm, "complete_chat", _bad_json)
            r_bad = client.post(
                "/api/brainstorm",
                json={"project_id": pid, "topic": "CO2 electroreduction", "ground_literature": False},
            )
            assert r_bad.status_code == 200
            bad_sess = r_bad.json()["session"]
            assert bad_sess["requires_model"] is True
            assert bad_sess["directions"] == []
            assert "JSON" in bad_sess["model_error"]
            assert brainstorm.list_sessions(project_id=pid) == []

            # 3. Critique / Evolve / Discuss / Roundtable on existing session without key must NOT mutate DB or Elo
            seeded = _seed_brainstorm_in_db(pid)
            cfg_no_key = config.load_config()
            cfg_no_key.chat.api_key = ""
            cfg_no_key.chat.base_url = "https://api.openai.com/v1"
            config.save_config(cfg_no_key)

            r_crit = client.post(f"/api/brainstorm/{seeded['id']}/critique", json={})
            assert r_crit.status_code == 200
            assert r_crit.json()["used_model"] is False
            crit_sess = r_crit.json()["session"]
            assert crit_sess["requires_model"] is True
            assert crit_sess["grounding_status"] == "error"
            assert crit_sess["grounding_warning"]
            db_after_crit = brainstorm.get_session(seeded["id"])
            assert [d["elo"] for d in db_after_crit["directions"]] == [1200, 1205]
            assert all(not d["critique"] for d in db_after_crit["directions"])

            r_evo = client.post(
                f"/api/brainstorm/{seeded['id']}/evolve",
                json={"direction_ids": ["dir_a", "dir_b"], "focus": "test"},
            )
            assert r_evo.status_code == 200
            assert r_evo.json()["used_model"] is False
            assert r_evo.json()["new_direction"] is None
            assert r_evo.json()["session"]["requires_model"] is True
            assert len(brainstorm.get_session(seeded["id"])["directions"]) == 2

            r_disc = client.post(
                f"/api/brainstorm/{seeded['id']}/discuss",
                json={"section": "3. 候选科研方向对比", "message": "该如何设计对照？"},
            )
            assert r_disc.status_code == 200
            assert r_disc.json()["used_model"] is False
            assert r_disc.json()["session"]["requires_model"] is True
            assert brainstorm.get_session(seeded["id"])["messages"] == []

            r_rt = client.post(
                f"/api/brainstorm/{seeded['id']}/roundtable",
                json={"profile_ids": [], "question": "交叉盲审", "promote_as_direction": True},
            )
            assert r_rt.status_code == 200
            assert r_rt.json()["roundtable"]["requires_model"] is True
            assert r_rt.json()["roundtable"]["turns"] == []
            assert r_rt.json()["roundtable"]["consensus"] == ""
            assert len(brainstorm.get_session(seeded["id"])["directions"]) == 2
            assert storage.list_knowledge_cards(pid, status="all") == []
        finally:
            client.put("/api/config", json={"chat": {"base_url": orig["chat"]["base_url"], "model": orig["chat"]["model"]}, "model_pool": []})


def test_council_requires_two_real_models_and_never_fakes_offline_roles(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert not hasattr(council, "_offline_turn")
    assert not hasattr(council, "_DEFAULT_OFFLINE_ROLES")

    # 1. Zero models configured
    cfg_zero = config.AppConfig()
    cfg_zero.chat.base_url = "https://api.openai.com/v1"
    cfg_zero.chat.api_key = ""
    cfg_zero.model_pool = []
    res_zero = asyncio.run(
        council.run_roundtable(topic="Catalyst activity", context="", profile_ids=[], cfg=cfg_zero)
    )
    assert res_zero["requires_model"] is True
    assert res_zero["model_error"] == "多模型交叉盲审至少需要配置 2 个可用真实模型，请在「设置 → 模型配置」中补充后重试。"
    assert res_zero["turns"] == []
    assert res_zero["entries"] == []
    assert res_zero["consensus"] == ""
    assert res_zero["synthesis"] == ""
    assert res_zero["live_count"] == 0

    # 2. Only 1 real model configured -> still blocked honestly
    cfg_one = config.AppConfig()
    cfg_one.chat.base_url = "https://api.openai.com/v1"
    cfg_one.chat.api_key = "sk-only-one"
    cfg_one.model_pool = [
        ModelProfile(id="m1", name="Model One", vendor="openai", base_url="https://api.openai.com/v1", api_key="sk-1", model="gpt-4o", enabled=True)
    ]
    res_one = asyncio.run(
        council.run_roundtable(topic="Catalyst activity", context="", profile_ids=["m1"], cfg=cfg_one)
    )
    assert res_one["requires_model"] is True
    assert res_one["turns"] == []
    assert res_one["consensus"] == ""

    # 3. Two real models configured but both fail -> honest requires_model
    cfg_two = config.AppConfig()
    cfg_two.privacy = PrivacyConfig(mode="shield")
    cfg_two.model_pool = [
        ModelProfile(id="m1", name="Model A", vendor="openai", base_url="https://api.openai.com/v1", api_key="sk-a", model="gpt-a", enabled=True),
        ModelProfile(id="m2", name="Model B", vendor="deepseek", base_url="https://api.deepseek.com/v1", api_key="sk-b", model="ds-b", enabled=True),
    ]

    async def _fail_llm(*args, **kwargs):
        raise RuntimeError("upstream 500")

    monkeypatch.setattr(council, "complete_chat", _fail_llm)
    res_fail = asyncio.run(
        council.run_roundtable(topic="XPS peak fitting", context="", profile_ids=["m1", "m2"], cfg=cfg_two)
    )
    assert res_fail["requires_model"] is True
    assert res_fail["turns"] == []
    assert res_fail["consensus"] == ""

    # 4. Two real cloud models under local_only -> blocked with zero turns & consensus
    cfg_two_local = cfg_two.model_copy(deep=True)
    cfg_two_local.privacy = PrivacyConfig(mode="local_only")
    res_local = asyncio.run(
        council.run_roundtable(topic="Confidential formula", context="", profile_ids=["m1", "m2"], cfg=cfg_two_local)
    )
    assert res_local["requires_model"] is True
    assert res_local["privacy_summary"]["blocked"] == 2
    assert res_local["turns"] == []
    assert res_local["consensus"] == ""

    # 5. Two real models succeeding -> real turns + consensus
    async def _ok_llm(cfg, messages, **kwargs):
        return LLMResponse(text=f"真实模型回复 ({cfg.model})：建议采用 XPS 分峰残差校验与双重复测。")

    monkeypatch.setattr(council, "complete_chat", _ok_llm)
    res_ok = asyncio.run(
        council.run_roundtable(topic="XPS fitting", context="", profile_ids=["m1", "m2"], enable_critique=False, cfg=cfg_two)
    )
    assert res_ok["requires_model"] is False
    assert res_ok["live_count"] == 2
    assert len(res_ok["turns"]) == 2
    assert len(res_ok["entries"]) == 2
    assert res_ok["consensus"] != ""
    assert res_ok["synthesis"] == res_ok["consensus"]


def test_exploration_no_template_suggestions_without_real_model(monkeypatch: pytest.MonkeyPatch) -> None:
    assert exploration.local_suggestions({"topics": ["DFT"], "notes": "test"}, None, []) == []

    with TestClient(app) as client:
        _seed_cloud_no_key(client)
        proj = _new_project(client, "R1 Exploration Honesty")
        pid = proj["id"]

        r_grow = client.post(
            f"/api/projects/{pid}/exploration",
            json={"revision": 0, "action": "grow", "profile": {"topics": ["电化学腐蚀"], "links": [], "notes": "", "auto_followup": True}},
        )
        assert r_grow.status_code == 200
        d_grow = r_grow.json()
        assert d_grow["requires_model"] is True
        assert d_grow["suggestions"] == []
        assert d_grow["nodes"] == []
        assert d_grow["model_error"]

        r_model = client.post(
            f"/api/projects/{pid}/exploration",
            json={"revision": 0, "action": "model", "profile": {"topics": ["电化学腐蚀"], "links": [], "notes": "", "auto_followup": True}},
        )
        assert r_model.status_code == 200
        d_model = r_model.json()
        assert d_model["requires_model"] is True
        assert d_model["suggestions"] == []
        assert d_model["nodes"] == []

        # Even if model is configured but returns junk JSON, no fake nodes are persisted
        client.put("/api/config", json={"chat": {"api_key": "sk-mock", "base_url": "https://api.openai.com/v1"}})

        async def _bad_json(*args, **kwargs):
            return LLMResponse(text="oops not json")

        monkeypatch.setattr(exploration, "complete_chat", _bad_json)
        r_bad = client.post(
            f"/api/projects/{pid}/exploration",
            json={"revision": 0, "action": "model", "profile": {"topics": ["电化学腐蚀"], "links": [], "notes": "", "auto_followup": True}},
        )
        assert r_bad.status_code == 200
        assert r_bad.json()["requires_model"] is True
        assert r_bad.json()["suggestions"] == []
        assert r_bad.json()["nodes"] == []


def test_image_queue_enforces_local_only_and_sanitizes_prompt_under_shield(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[dict[str, Any]] = []

    class _SpyAsyncClient:
        def __init__(self, *args, **kwargs):
            pass

        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc, tb):
            return False

        async def post(self, url, headers=None, json=None, data=None, files=None):
            calls.append({"url": url, "headers": headers or {}, "json": json, "data": data, "files": files})
            return httpx.Response(200, json={"data": [{"b64_json": "iVBORw0KGgo="}]})

        async def get(self, url, headers=None):
            calls.append({"method": "GET", "url": url, "headers": headers or {}})
            return httpx.Response(200, content=b"PNG")

    monkeypatch.setattr(image_queue, "IMAGE_HISTORY_DIR", tmp_path / "img_hist")
    monkeypatch.setattr(image_queue.httpx, "AsyncClient", _SpyAsyncClient)

    # 1. local_only blocks outbound cloud image generation AND reference image upload (0 HTTP calls, no ref file saved)
    cfg_local = config.AppConfig()
    cfg_local.chat.base_url = "https://api.openai.com/v1"
    cfg_local.chat.api_key = "sk-cloud-key"
    cfg_local.image.use_chat_credentials = True
    cfg_local.privacy = PrivacyConfig(mode="local_only")
    monkeypatch.setattr(image_queue, "load_config", lambda: cfg_local)

    job = asyncio.run(
        image_queue.submit_image_job(
            prompt="Proprietary alloy diagram for secret-proj",
            reference_bytes=b"\x89PNG\r\n\x1a\nFAKE",
            reference_name="secret_ref.png",
        )
    )
    assert job["status"] == "error"
    assert job["error"] == "已开启纯本地隐私隔离，已阻止向云端生图接口发送 Prompt 与参考图"
    assert calls == []
    assert not (tmp_path / "img_hist").exists()

    # Direct _execute_image_job call under local_only must also perform 0 HTTP requests
    queued = storage.create_image_job(prompt="Direct exec", model="gpt-image-1", size="1024x1024", count=1)
    asyncio.run(image_queue._execute_image_job(queued["id"], "https://api.openai.com/v1", "sk-cloud-key"))
    assert calls == []
    assert storage.get_image_job(queued["id"])["status"] == "error"
    assert storage.get_image_job(queued["id"])["error"] == "已开启纯本地隐私隔离，已阻止向云端生图接口发送 Prompt 与参考图"

    # 2. shield mode sanitizes prompt & adds no-train headers before sending outbound
    cfg_shield = config.AppConfig()
    cfg_shield.chat.base_url = "https://api.openai.com/v1"
    cfg_shield.chat.api_key = "sk-cloud-key"
    cfg_shield.image.use_chat_credentials = True
    cfg_shield.privacy = PrivacyConfig(
        mode="shield",
        send_no_train_headers=True,
        custom_terms=[PrivacyTermRule(term="SecretCatalystX", category="compound", alias="")],
    )
    monkeypatch.setattr(image_queue, "load_config", lambda: cfg_shield)

    async def _run_shield_job():
        j = await image_queue.submit_image_job(
            prompt=r"Schematic of SecretCatalystX from C:\LabData\sample.csv contact alice@univ.edu"
        )
        await asyncio.sleep(0.05)
        return j

    shield_job = asyncio.run(_run_shield_job())
    assert len(calls) == 1
    sent_prompt = calls[0]["json"]["prompt"]
    assert "SecretCatalystX" not in sent_prompt
    assert r"C:\LabData\sample.csv" not in sent_prompt
    assert "alice@univ.edu" not in sent_prompt
    assert calls[0]["headers"].get("X-No-Train") == "1"
    assert "SecretCatalystX" not in shield_job["prompt"]


def test_knowledge_metabolism_quarantines_auto_outputs_until_approved(monkeypatch: pytest.MonkeyPatch) -> None:
    with TestClient(app) as client:
        proj = _new_project(client, "R1 Knowledge Quarantine")
        pid = proj["id"]

        # 1. Conversation turn: failed tool, empty error tool, numeric tool, abstract literature, empty-abstract literature
        conv = client.post("/api/conversations", json={"project_id": pid, "title": "Quarantine Run"}).json()["conversation"]
        parts = [
            {"id": "p1", "type": "tool", "name": "run_python", "input": {"code": "1/0"}, "output": "ZeroDivisionError: division by zero", "error": True},
            {"id": "p2", "type": "tool", "name": "run_shell", "input": {"command": "bad"}, "output": "   ", "error": True},
            {"id": "p3", "type": "tool", "name": "run_python", "input": {"code": "print(0.95)"}, "output": "ACC=0.9523\nExit code: 0", "error": False},
            {
                "id": "p4",
                "type": "sources",
                "result": {
                    "papers": [
                        {"title": "With Abstract Paper", "doi": "10.1000/withabs", "year": 2025, "venue": "JACS", "abstract": "Measured EIS impedance across temperatures."},
                        {"title": "Empty Abstract Noise", "doi": "10.1000/emptyabs", "year": 2025, "venue": "Unknown", "abstract": "   "},
                    ]
                },
            },
        ]
        project_hub.metabolize_conversation_turn(project_id=pid, conversation_id=conv["id"], conversation_title=conv["title"], parts=parts)

        # 2. Brainstorm: locked direction + high-Elo + critique + abstract/empty-abstract lit; plus requires_model session ignored
        project_hub.metabolize_brainstorm_session({"id": "bs_skip", "project_id": pid, "requires_model": True, "directions": [{"id": "x", "title": "Should Skip"}]})
        project_hub.metabolize_brainstorm_session(
            {
                "id": "bs_ok",
                "project_id": pid,
                "title": "XRD Brainstorm",
                "selected_direction_id": "d1",
                "directions": [
                    {
                        "id": "d1",
                        "letter": "A",
                        "title": "Operando XRD Shift Tracking",
                        "hypothesis": "Peak broadening tracks strain onset.",
                        "method": "Time-resolved XRD.",
                        "critique": "Potential overlap with binder diffraction peak at 22 deg.",
                        "elo": 1350,
                        "novelty": 8,
                        "feasibility": 8,
                        "literature_gap": "Few cycling studies.",
                    }
                ],
                "literature": [
                    {"title": "BS Lit With Abstract", "doi": "10.1000/bs1", "abstract": "High-resolution operando XRD study."},
                    {"title": "BS Lit Empty Abstract", "doi": "10.1000/bs2", "abstract": ""},
                ],
            }
        )

        # 3. Roundtable: offline/error/requires_model rejected; live_count=2 quarantined as candidate
        assert project_hub.metabolize_roundtable_result(
            project_id=pid, conversation_id=conv["id"], title="Offline RT",
            result={"requires_model": True, "live_count": 0, "synthesis": "多模型交叉盲审至少需要配置 2 个可用真实模型。"},
        )["created"] == 0
        assert project_hub.metabolize_roundtable_result(
            project_id=pid, conversation_id=conv["id"], title="Error RT",
            result={"live_count": 0, "entries": [{"name": "sim_deepseek", "status": "done", "source": "offline_role"}], "synthesis": "本机离线推演内容超过二十四个字符的占位总结。"},
        )["created"] == 0
        assert project_hub.metabolize_roundtable_result(
            project_id=pid, conversation_id=conv["id"], title="Real RT",
            result={
                "requires_model": False,
                "live_count": 2,
                "entries": [
                    {"name": "Model A", "status": "done", "source": "live_model"},
                    {"name": "Model B", "status": "done", "source": "live_model"},
                ],
                "synthesis": "双方一致认为应补充 XPS C1s/O1s 分峰重复测与独立基线对照实验。",
            },
        )["created"] == 1

        # 4. Paper project bib & peer review major issue also quarantined
        project_hub.metabolize_paper_project(
            {
                "id": "pap_r1",
                "project_id": pid,
                "title": "Solid Electrolyte Study",
                "figures": [],
                "bib_report": {"entries": [{"key": "ref1", "status": "verified", "title": "Verified Bib Paper", "year": "2024", "doi": "10.1000/bib1", "source": "CrossRef"}]},
                "review_report": {"peer_review": {"major_issues": ["Missing error bars across three independent cell batches."]}},
            }
        )

        # ZERO active cards; ZERO prompt context injection; empty abstracts never stored!
        assert storage.list_knowledge_cards(pid, status="active") == []
        assert project_hub.build_knowledge_context(pid, target="chat") == ""
        cands = storage.list_knowledge_cards(pid, status="candidate")
        assert len(cands) >= 7
        assert all(c["review_state"] == "pending" and c["pinned"] is False for c in cands)
        titles = {c["title"] for c in cands}
        assert "Empty Abstract Noise" not in titles
        assert "BS Lit Empty Abstract" not in titles
        assert "Should Skip" not in titles

        # Legacy unreviewed active brainstorm card must still be excluded from build_knowledge_context
        storage.upsert_knowledge_card(
            project_id=pid,
            card_type="method_decision",
            title="Legacy Unreviewed Brainstorm Active",
            summary="Should not inject without approval.",
            source_type="brainstorm",
            status="active",
            review_state="not_required",
        )
        assert "Legacy Unreviewed Brainstorm Active" not in project_hub.build_knowledge_context(pid, target="chat")

        # Approving one candidate lets ONLY that approved card enter prompt context
        rt_card = next(c for c in cands if c["title"].startswith("圆桌共识：Real RT"))
        approved = project_hub.review_knowledge_card(pid, rt_card["id"], decision="confirm", reason="已核对实验设计")
        assert approved["card"]["status"] == "active"
        ctx = project_hub.build_knowledge_context(pid, target="chat")
        assert "圆桌共识：Real RT" in ctx
        assert "Operando XRD Shift Tracking" not in ctx

        # AI distill must also quarantine method_decision & failure_lesson syntheses as candidates
        client.put("/api/config", json={"chat": {"base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5"}, "privacy": {"mode": "shield"}})
        project_hub.create_manual_knowledge_card(pid, card_type="verified_finding", title="Manual Fact", summary="Confirmed baseline 12.3%.")

        async def _fake_distill(*, messages, **kwargs):
            return LLMResponse(
                text=json.dumps(
                    {
                        "syntheses": [
                            {"card_type": "method_decision", "title": "Distilled Method", "summary": "Use dual baseline."},
                            {"card_type": "failure_lesson", "title": "Distilled Lesson", "summary": "Avoid high ramp rate.", "avoid_rule": "Keep <=5 K/min."},
                        ],
                        "superseded_ids": [rt_card["id"]],
                        "brief": "Proposed 2 candidates.",
                    }
                )
            )

        monkeypatch.setattr(project_hub, "complete_chat", _fake_distill)
        d_res = asyncio.run(project_hub.distill_project_knowledge(pid))
        assert d_res["superseded_ids"] == []
        for title in ("Distilled Method", "Distilled Lesson"):
            card = next(c for c in storage.list_knowledge_cards(pid, status="candidate") if c["title"] == title)
            assert card["review_state"] == "pending"
            assert card["verification_source"] == "auto_distill"
            assert title not in project_hub.build_knowledge_context(pid, target="chat")


def test_lab_workers_and_paper_audit_clean_metadata(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    lw_src = inspect.getsource(lab_workers)
    assert "AppData/Roaming/uv" not in lw_src
    assert "cpython-3.12-windows-x86_64-none" not in lw_src

    fake_py = tmp_path / "custom_math_python.exe"
    fake_py.write_bytes(b"")
    monkeypatch.setenv("PROBELAB_MATH_PYTHON", str(fake_py))
    assert lab_workers.math_python() == str(fake_py)

    pa_src = inspect.getsource(paper_audit)
    assert "probelab.local" not in pa_src
    assert "research@probelab.local" not in pa_src

    monkeypatch.delenv("PROBELAB_CROSSREF_MAILTO", raising=False)
    ua_default = paper_audit._build_audit_user_agent()
    assert ".local" not in ua_default and "ProbeLab/1.1" in ua_default

    monkeypatch.setenv("PROBELAB_CROSSREF_MAILTO", "bad@internal.local")
    assert ".local" not in paper_audit._build_audit_user_agent()

    monkeypatch.setenv("PROBELAB_CROSSREF_MAILTO", "lab@example.org")
    assert "mailto:lab@example.org" in paper_audit._build_audit_user_agent()
