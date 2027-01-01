"""Core backend verification suite for ProbeLab Scientific Research Agent."""
from __future__ import annotations

import io
import zipfile
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image

from app.files.workspace_fs import export_markdown_bytes, resolve_safe_path
from app.main import app
from app.media.vectorizer import validate_safe_svg, vectorize_raster_bytes
from app.presentation.generator import build_presentation
from app.presentation.preview import render_pptx_preview
from app.skills.importer import inspect_skill_zip


def test_workspace_path_containment(tmp_path: Path) -> None:
    safe = resolve_safe_path(tmp_path, "reports/survey.md")
    assert safe.parent.name == "reports"
    try:
        resolve_safe_path(tmp_path, "../../outside.txt")
        assert False, "Expected path traversal rejection"
    except ValueError:
        pass


def test_pptx_generation_and_svg_preview(tmp_path: Path) -> None:
    spec = {
        "deckTitle": "DeepLab Scientific Demo",
        "theme": "academic",
        "slides": [
            {"layout": "cover", "title": "Autonomous Scientific Discovery", "subtitle": "Multi-Agent Research Platform"},
            {"layout": "metrics", "title": "Key Benchmarks", "metrics": [{"value": "94.2%", "label": "Accuracy"}, {"value": "3.1x", "label": "Speedup"}]},
            {"layout": "table", "title": "Method Comparison", "columns": ["Method", "F1", "Latency"], "rows": [["Baseline", "0.84", "42ms"], ["Proposed", "0.91", "19ms"]]},
            {"layout": "bar", "title": "Ablation Results", "unit": "%", "series": [{"label": "Full", "value": 92}, {"label": "No Gate", "value": 85}]},
        ],
    }
    out = tmp_path / "slides" / "demo.pptx"
    info = build_presentation(spec, out, tmp_path)
    assert info["slide_count"] == 4
    assert out.is_file()

    preview = render_pptx_preview(out)
    assert preview["slide_count"] == 4
    assert preview["slides"][0]["svg"].startswith("<svg")
    assert "Autonomous Scientific Discovery" in preview["slides"][0]["svg"]


def test_raster_to_svg_vectorizer_and_security() -> None:
    img = Image.new("RGB", (64, 48), (20, 90, 180))
    for x in range(16, 48):
        for y in range(12, 36):
            img.putpixel((x, y), (240, 180, 40))
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    svg, w, h, layers = vectorize_raster_bytes(buf.getvalue(), max_colors=6)
    assert w == 64 and h == 48 and layers >= 2
    assert validate_safe_svg(svg) == svg
    try:
        validate_safe_svg('<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>')
        assert False, "Expected unsafe SVG rejection"
    except ValueError:
        pass


def test_markdown_export_docx() -> None:
    data, mime, filename = export_markdown_bytes("# Heading\n\n- Point 1\n- Point 2\n", "docx", "demo")
    assert filename == "demo.docx"
    assert "wordprocessingml" in mime
    assert data[:2] == b"PK"


def test_zip_skill_inspector() -> None:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr(
            "repo-main/skills/test-bio-skill/SKILL.md",
            "---\nname: test-bio-skill\ndescription: Run bioinformatics workflow.\n---\n\n# Steps\n1. Run QC.\n",
        )
    summary = inspect_skill_zip(buf.getvalue())
    assert summary["total"] == 1
    assert summary["installable"] == 1
    assert summary["skills"][0]["slug"] == "test-bio-skill"


def test_fastapi_endpoints() -> None:
    with TestClient(app) as client:
        r = client.get("/api/health")
        assert r.status_code == 200 and r.json()["ok"] is True and r.json()["brainstorm"] is True

        m = client.get("/api/meta")
        assert m.status_code == 200
        assert len(m.json()["workflow_modes"]) == 5
        assert all(mode["is_core"] for mode in m.json()["workflow_modes"])

        v = client.get("/api/paper/venues")
        assert v.status_code == 200
        assert len(v.json()["venues"]) >= 10

        sk = client.get("/api/skills")
        assert sk.status_code == 200
        assert sk.json()["count"] >= 6

        c = client.post("/api/conversations", json={"title": "Test Research Task", "workflow_mode": "deep_survey"})
        assert c.status_code == 200
        cid = c.json()["conversation"]["id"]

        w = client.put(f"/api/conversations/{cid}/files/write", json={"path": "notes.md", "content": "# Research\nHello $E=mc^2$"})
        assert w.status_code == 200
        assert w.json()["preview_kind"] == "markdown"

        dl = client.post("/api/conversations/batch-delete", json={"ids": [cid]})
        assert dl.status_code == 200 and dl.json()["deleted"] == 1


def test_phase2_volume_samples_and_terminal() -> None:
    import base64
    import numpy as np

    with TestClient(app) as client:
        c = client.post("/api/conversations", json={"title": "Phase2 Lab", "workflow_mode": "auto_pilot"})
        cid = c.json()["conversation"]["id"]

        # Seed PDB + NIfTI + STL samples
        seeded = client.post(f"/api/conversations/{cid}/samples/seed")
        assert seeded.status_code == 200
        paths = [x["path"] for x in seeded.json()["created"]]
        assert "samples/alpha_helix.pdb" in paths
        assert "samples/brain_phantom.nii.gz" in paths
        assert "samples/torus_knot.stl" in paths

        # Verify NIfTI volume parsing API
        vol_resp = client.get(f"/api/conversations/{cid}/volume/data", params={"path": "samples/brain_phantom.nii.gz"})
        assert vol_resp.status_code == 200
        vdata = vol_resp.json()
        assert vdata["metadata"]["format"] == "NIfTI"
        assert vdata["metadata"]["shape"] == [64, 64, 48]
        raw_bytes = base64.b64decode(vdata["data_b64"])
        assert len(raw_bytes) == 64 * 64 * 48 * 2

        # Verify WebSocket terminal execution
        with client.websocket_connect(f"/api/conversations/{cid}/terminal/ws") as ws:
            welcome = ws.receive_json()
            assert welcome["type"] == "output"
            prompt = ws.receive_json()
            assert prompt["type"] == "prompt"
            ws.send_json({"type": "exec", "command": "python -c \"print('PHASE2_OK')\""})
            collected = ""
            for _ in range(15):
                msg = ws.receive_json()
                if msg["type"] == "output":
                    collected += msg["data"]
                elif msg["type"] == "done":
                    assert msg["exit_code"] == 0
                    break
            assert "PHASE2_OK" in collected

        client.post("/api/conversations/batch-delete", json={"ids": [cid]})


def test_api_contract_alignment_and_config_validation() -> None:
    with TestClient(app) as client:
        # 1. Config GET & validated appearance/theme round-trip
        orig = client.get("/api/config")
        assert orig.status_code == 200
        cfg = orig.json()["config"]
        assert "appearance" in cfg and "preset" in cfg["appearance"]

        # Valid appearance + theme update
        ok_resp = client.put(
            "/api/config",
            json={
                "theme": "dark",
                "appearance": {
                    "preset": "obsidian",
                    "accent_color": "#3B82F6",
                    "surface_tint": "pure",
                    "font_scale": "comfortable",
                    "splash_enabled": True,
                    "brand_name": "ProbeLab",
                    "hero_slogan": "严谨致知",
                },
            },
        )
        assert ok_resp.status_code == 200
        updated = ok_resp.json()["config"]
        assert updated["theme"] == "dark"
        assert updated["appearance"]["accent_color"] == "#3b82f6"
        assert updated["appearance"]["font_scale"] == "comfortable"

        # Invalid hex color, invalid theme, invalid surface_tint, out-of-bounds max_turns must fail cleanly (400)
        assert client.put("/api/config", json={"appearance": {"accent_color": "not-a-color"}}).status_code == 400
        assert client.put("/api/config", json={"appearance": {"surface_tint": "neon"}}).status_code == 400
        assert client.put("/api/config", json={"theme": "sepia"}).status_code == 400
        assert client.put("/api/config", json={"chat": {"max_turns": 999}}).status_code == 400

        # Restore original config state cleanly
        client.put("/api/config", json={"theme": cfg["theme"], "appearance": cfg["appearance"]})

        # 2. Project validation + PATCH rename
        assert client.post("/api/projects", json={"name": "   "}).status_code == 400
        p_create = client.post("/api/projects", json={"name": "Bio Project"})
        assert p_create.status_code == 200
        pid = p_create.json()["project"]["id"]
        p_patch = client.patch(f"/api/projects/{pid}", json={"name": "Bio Project v2", "description": "Updated"})
        assert p_patch.status_code == 200
        assert p_patch.json()["project"]["name"] == "Bio Project v2"
        assert client.patch(f"/api/projects/{pid}", json={"name": "  "}).status_code == 400
        assert client.patch("/api/projects/nonexistent-id", json={"name": "X"}).status_code == 404

        # 3. Conversation consistent `running` flag across POST / GET / PATCH + title rename validation
        c_create = client.post("/api/conversations", json={"title": "Contract Test", "project_id": pid})
        assert c_create.status_code == 200
        conv = c_create.json()["conversation"]
        assert conv["running"] is False
        cid = conv["id"]

        c_patch = client.patch(f"/api/conversations/{cid}", json={"title": "Contract Test Renamed"})
        assert c_patch.status_code == 200
        assert c_patch.json()["conversation"]["title"] == "Contract Test Renamed"
        assert c_patch.json()["conversation"]["running"] is False
        assert client.patch(f"/api/conversations/{cid}", json={"title": "   "}).status_code == 400

        c_get = client.get(f"/api/conversations/{cid}")
        assert c_get.status_code == 200
        assert c_get.json()["conversation"]["running"] is False

        client.post("/api/conversations/batch-delete", json={"ids": [cid]})


def test_brainstorm_studio_full_lifecycle(monkeypatch: pytest.MonkeyPatch) -> None:
    import json
    from app import config
    from app.agents import brainstorm
    from app.agents.llm_client import LLMResponse

    async def _fake_brainstorm_llm(cfg, messages, **kwargs):
        prompt_text = "\n".join(str(m.get("content") or "") for m in messages)
        if "假说演化智能体" in prompt_text:
            return LLMResponse(
                text=json.dumps(
                    {
                        "title": "融合界面抑制假说",
                        "angle": "融合演化",
                        "hypothesis": "梯度氟化与低样本主动学习联合优化抑制枝晶生长。",
                        "method": "对照对称电池与多随机种子消融。",
                        "literature_gap": "现有工作少见协同验证。",
                        "critique": "需控变量拆分双模块贡献。",
                        "next_step": "构建最小基准集。",
                        "novelty": 8,
                        "feasibility": 8,
                        "impact": 9,
                    },
                    ensure_ascii=False,
                )
            )
        if "科研头脑风暴主理人" in prompt_text:
            return LLMResponse(
                text=json.dumps(
                    [
                        {
                            "title": f"固态界面假说 {ch}",
                            "angle": "机理建模",
                            "hypothesis": f"围绕方向 {ch} 的可证伪科学假说。",
                            "method": "对称电池对照实验与误差分析。",
                            "literature_gap": "缺少低样本定量基准。",
                            "critique": "需要验证循环稳定性。",
                            "next_step": "48 小时完成基线实验。",
                            "novelty": 8,
                            "feasibility": 7,
                            "impact": 8,
                        }
                        for ch in ("A", "B", "C", "D")
                    ],
                    ensure_ascii=False,
                )
            )
        if "待评审方向列表" in prompt_text:
            return LLMResponse(
                text=json.dumps(
                    [
                        {"id": f"dir_{i}", "novelty": 8, "feasibility": 8, "impact": 8, "elo": 1240 + i, "critique": "需补充强基线对照。"}
                        for i in range(10)
                    ],
                    ensure_ascii=False,
                )
            )
        return LLMResponse(text="建议固定随机种子与同一数据划分，先完成强基线对照与分步消融。")

    orig_cfg = config.load_config()
    cfg_live = orig_cfg.model_copy(deep=True)
    cfg_live.chat.base_url = "https://api.openai.com/v1"
    cfg_live.chat.api_key = "sk-test-brainstorm"
    config.save_config(cfg_live)
    monkeypatch.setattr(brainstorm, "complete_chat", _fake_brainstorm_llm)

    try:
        with TestClient(app) as client:
            # Use an isolated temporary project so we do not pollute the default exploration tree
            p_resp = client.post("/api/projects", json={"name": "Brainstorm Test Lab"})
            assert p_resp.status_code == 200
            pid = p_resp.json()["project"]["id"]

            # 1. Create brainstorm session (mocked real model mode)
            created = client.post(
                "/api/brainstorm",
                json={
                    "project_id": pid,
                    "topic": "低样本固态电解质界面枝晶抑制机制建模",
                    "discipline": "物理与材料科学",
                    "lens": "cross_domain",
                    "ground_literature": False,
                },
            )
            assert created.status_code == 200
            sess = created.json()["session"]
            sid = sess["id"]
            assert created.json()["used_model"] is True
            assert sess["stage"] == "diverge"
            assert len(sess["directions"]) == 4
            assert "## 1. 研究议题与核心痛点" in sess["document_md"]
            assert "## 3. 候选科研方向对比" in sess["document_md"]

            # 2. List & Get
            listed = client.get(f"/api/brainstorm?project_id={pid}")
            assert listed.status_code == 200
            assert any(s["id"] == sid for s in listed.json()["sessions"])
            fetched = client.get(f"/api/brainstorm/{sid}")
            assert fetched.status_code == 200 and fetched.json()["session"]["id"] == sid

            # 3. Peer-review critique & Elo ranking (match real generated IDs)
            real_ids = [d["id"] for d in sess["directions"]]

            async def _crit_aware_llm(cfg, messages, **kwargs):
                prompt_text = "\n".join(str(m.get("content") or "") for m in messages)
                if "虚拟审稿人" in prompt_text:
                    return LLMResponse(
                        text=json.dumps(
                            [
                                {"id": did, "novelty": 8, "feasibility": 8, "impact": 8, "elo": 1220 + idx * 15, "critique": "需补充强基线对照与统计检验。"}
                                for idx, did in enumerate(real_ids)
                            ],
                            ensure_ascii=False,
                        )
                    )
                return await _fake_brainstorm_llm(cfg, messages, **kwargs)

            monkeypatch.setattr(brainstorm, "complete_chat", _crit_aware_llm)
            critiqued = client.post(f"/api/brainstorm/{sid}/critique", json={"ground_literature": False})
            assert critiqued.status_code == 200
            sess = critiqued.json()["session"]
            assert critiqued.json()["used_model"] is True
            assert sess["stage"] == "critique"
            elos = [d["elo"] for d in sess["directions"]]
            assert elos == sorted(elos, reverse=True)

            # 4. Multi-direction evolution fusion (2 directions -> adds direction E)
            d0, d1 = sess["directions"][0]["id"], sess["directions"][1]["id"]
            evolved = client.post(
                f"/api/brainstorm/{sid}/evolve",
                json={"direction_ids": [d0, d1], "focus": "兼顾低样本效率与物理可解释性"},
            )
            assert evolved.status_code == 200
            assert evolved.json()["used_model"] is True
            new_dir = evolved.json()["new_direction"]
            assert new_dir["letter"] == "E"
            assert len(evolved.json()["session"]["directions"]) == 5

            # 5. Select & lock direction
            selected = client.post(f"/api/brainstorm/{sid}/select", json={"direction_id": new_dir["id"]})
            assert selected.status_code == 200
            sess = selected.json()["session"]
            assert sess["selected_direction_id"] == new_dir["id"]
            assert sess["stage"] == "commit"
            assert "已锁定主攻方向" in sess["document_md"]

            # 6. Section-level discussion ("讨论")
            before_msgs = len(sess["messages"])
            discussed = client.post(
                f"/api/brainstorm/{sid}/discuss",
                json={"section": "4. 选定主攻假说与验证路径", "message": "如何设计最具说服力的消融对照组？"},
            )
            assert discussed.status_code == 200
            assert discussed.json()["used_model"] is True
            sess = discussed.json()["session"]
            assert len(sess["messages"]) == before_msgs + 2
            assert sess["messages"][-1]["section"] == "4. 选定主攻假说与验证路径"
            assert "分节讨论" in sess["document_md"]

            # 7. Living document manual edit + resync
            edited = client.put(f"/api/brainstorm/{sid}/document", json={"document_md": "# 手工修订版\n\n测试内容\n"})
            assert edited.status_code == 200
            assert edited.json()["session"]["document_md"].startswith("# 手工修订版")

            resynced = client.put(f"/api/brainstorm/{sid}/document", json={"resync": True})
            assert resynced.status_code == 200
            assert "## 1. 研究议题与核心痛点" in resynced.json()["session"]["document_md"]

            # 8. Promote locked direction directly into Exploration Tree
            promoted = client.post(f"/api/brainstorm/{sid}/promote-exploration")
            assert promoted.status_code == 200
            pnode = promoted.json()["node"]
            assert pnode["origin"] == "brainstorm"
            space = client.get(f"/api/projects/{pid}/exploration")
            assert space.status_code == 200
            assert any(n["id"] == pnode["id"] for n in space.json()["nodes"])

            # 9. Delete brainstorm session
            deleted = client.delete(f"/api/brainstorm/{sid}")
            assert deleted.status_code == 200 and deleted.json()["deleted"] is True
            assert client.get(f"/api/brainstorm/{sid}").status_code == 404
    finally:
        config.save_config(orig_cfg)


def test_round1_model_pool_privacy_shield_and_roundtable() -> None:
    import time as _time
    from app.agents.privacy import PrivacyBlockedError, PrivacySession, StreamingRestorer, check_endpoint_allowed
    from app.config import PrivacyConfig, PrivacyTermRule

    # 1. Unit test StreamingRestorer across arbitrary token boundaries & local-only firewall
    pcfg = PrivacyConfig(
        mode="shield",
        obfuscate_numbers=True,
        custom_terms=[PrivacyTermRule(term="Comp-X99", category="compound", alias="[MAT_ALPHA]")],
    )
    sess = PrivacySession(mode="shield", target_host="api.deepseek.com", is_local=False, restore_enabled=True)
    raw = r"测试路径 C:\Users\Lab\data.csv 中 Comp-X99 针对序列 MKWVTFISLLFLFSSAYSRGVFRR 的活性 0.0428，联系 pi@lab.edu。"
    masked = sess.sanitize_text(raw, pcfg)
    assert "Comp-X99" not in masked
    assert "C:\\Users\\Lab\\data.csv" not in masked
    assert "MKWVTFISLLFLFSSAYSRGVFRR" not in masked
    assert "0.0428" not in masked
    assert "pi@lab.edu" not in masked
    assert "[MAT_ALPHA]" in masked

    # Stream character-by-character / 3-char chunks to prove zero split-token leaks
    restorer = StreamingRestorer(sess)
    rebuilt = "".join(restorer.feed(masked[i : i + 3]) for i in range(0, len(masked), 3)) + restorer.flush()
    assert rebuilt == raw

    # Local-only hard firewall blocks cloud URLs and allows localhost
    local_cfg = PrivacyConfig(mode="local_only")
    check_endpoint_allowed("http://127.0.0.1:11434/v1", local_cfg, "deepseek-r1:14b")
    try:
        check_endpoint_allowed("https://api.deepseek.com/v1", local_cfg, "deepseek-reasoner")
        assert False, "Expected PrivacyBlockedError for cloud endpoint in local_only mode"
    except PrivacyBlockedError:
        pass

    with TestClient(app) as client:
        orig_cfg = client.get("/api/config").json()["config"]
        health = client.get("/api/health").json()
        assert health["multi_model_council"] is True
        assert health["privacy_shield"] is True

        # 2. Save multi-model pool + verify secret masking & preservation on subsequent edit
        pool_update = client.put(
            "/api/config",
            json={
                "model_pool": [
                    {
                        "id": "ds_r1",
                        "name": "DeepSeek R1",
                        "vendor": "deepseek",
                        "provider_type": "openai",
                        "base_url": "https://api.deepseek.com/v1",
                        "api_key": "sk-deepseek-secret-9999",
                        "model": "deepseek-reasoner",
                        "role_hint": "深度逻辑推演",
                        "temperature": 0.3,
                        "context_window": 128000,
                        "enabled": True,
                        "is_local": False,
                    },
                    {
                        "id": "local_ollama",
                        "name": "Ollama Local",
                        "vendor": "ollama",
                        "provider_type": "openai",
                        "base_url": "http://127.0.0.1:11434/v1",
                        "model": "deepseek-r1:14b",
                        "role_hint": "本机离线保密推理",
                        "temperature": 0.3,
                        "context_window": 65536,
                        "enabled": True,
                        "is_local": True,
                    },
                ],
                "privacy": {
                    "mode": "shield",
                    "obfuscate_numbers": True,
                    "custom_terms": [{"term": "Comp-X99", "category": "compound", "alias": "Mat-Alpha"}],
                },
            },
        )
        assert pool_update.status_code == 200
        pc = pool_update.json()["config"]
        assert len(pc["model_pool"]) == 2
        ds = next(m for m in pc["model_pool"] if m["id"] == "ds_r1")
        assert ds["has_api_key"] is True
        assert "secret" not in ds["api_key_preview"]

        # Update name without re-sending api_key -> secret must remain preserved!
        pool_update2 = client.put(
            "/api/config",
            json={
                "model_pool": [
                    {
                        "id": "ds_r1",
                        "name": "DeepSeek R1 Pro",
                        "vendor": "deepseek",
                        "provider_type": "openai",
                        "base_url": "https://api.deepseek.com/v1",
                        "model": "deepseek-reasoner",
                        "role_hint": "深度推演",
                        "temperature": 0.3,
                        "context_window": 128000,
                        "enabled": True,
                        "is_local": False,
                    }
                ]
            },
        )
        assert pool_update2.status_code == 200
        assert pool_update2.json()["config"]["model_pool"][0]["has_api_key"] is True

        # 3. Privacy preview & audit endpoints
        prev = client.post(
            "/api/privacy/preview",
            json={
                "text": r"文件 C:\Users\Lab\x.csv 中 Comp-X99 实测 0.0428，联系 a@b.org",
                "target_url": "https://api.deepseek.com/v1",
            },
        )
        assert prev.status_code == 200
        pdata = prev.json()
        assert pdata["blocked"] is False
        assert pdata["total_masked"] >= 4
        assert "Comp-X99" not in pdata["sanitized_text"]
        assert "Comp-X99" in pdata["restored_text"]

        audits = client.get("/api/privacy/audits")
        assert audits.status_code == 200 and "audits" in audits.json()

        # Restore empty pool and verify honest requires_model behavior (no fake offline roundtable!)
        client.put(
            "/api/config",
            json={
                "model_pool": [],
                "privacy": orig_cfg.get("privacy") or {"mode": "shield"},
            },
        )

        # 4. Brainstorm requires real model & roundtable requires >=2 live models (no offline fake roles)
        from app.agents import brainstorm as _bs
        seeded_bs = _bs._save_session(
            {
                "id": "bs_council_r1",
                "project_id": "default",
                "title": "固态电池界面枝晶多尺度建模",
                "topic": "固态电池界面枝晶多尺度建模",
                "discipline": "物理与材料科学",
                "lens": "multi_angle",
                "stage": "diverge",
                "selected_direction_id": "",
                "directions": [
                    {"id": "d_c1", "letter": "A", "title": "约束建模", "hypothesis": "物理正则降方差。", "method": "对称电池对照。", "elo": 1200, "novelty": 7, "feasibility": 7, "impact": 7}
                ],
                "literature": [],
                "messages": [],
                "document_md": "# Seeded\n",
                "created_at": _time.time(),
                "updated_at": _time.time(),
            }
        )
        sid = seeded_bs["id"]
        rt = client.post(
            f"/api/brainstorm/{sid}/roundtable",
            json={"profile_ids": [], "question": "哪种物理约束最能提升低样本泛化？", "promote_as_direction": True},
        )
        assert rt.status_code == 200
        rt_data = rt.json()
        assert rt_data["roundtable"]["requires_model"] is True
        assert rt_data["roundtable"]["turns"] == []
        assert rt_data["roundtable"]["consensus"] == ""
        assert len(rt_data["session"]["directions"]) == 1
        client.delete(f"/api/brainstorm/{sid}")

        # 5. Focused Chat Multi-Model Roundtable via SSE runtime honestly reports requires_model when <2 models
        c_resp = client.post("/api/conversations", json={"title": "Council Chat Test"})
        cid = c_resp.json()["conversation"]["id"]
        send_resp = client.post(
            f"/api/conversations/{cid}/messages",
            json={
                "text": "请多模型评估图神经网络在分子性质预测中的过平滑缓解策略",
                "mode_params": {"roundtable_enabled": True, "roundtable_models": [], "roundtable_critique": True},
            },
        )
        assert send_resp.status_code == 200
        for _ in range(30):
            conv_state = client.get(f"/api/conversations/{cid}").json()
            if not conv_state["conversation"]["running"]:
                break
            _time.sleep(0.1)
        msgs = conv_state["messages"]
        assistant_msg = next(m for m in msgs if m["role"] == "assistant")
        council_part = next(p for p in assistant_msg["parts"] if p.get("type") == "council")
        assert council_part["council"]["requires_model"] is True
        assert council_part["council"]["turns"] == []
        assert council_part["council"]["consensus"] == ""
        client.post("/api/conversations/batch-delete", json={"ids": [cid]})


def test_round2_cli_agents_bridge_and_hybrid_council(tmp_path: Path) -> None:
    import sys
    import time as _time
    from app.agents import cli_agents
    from app.agents.privacy import PrivacyBlockedError
    from app.config import CliAgentConfig, PrivacyConfig

    # Create a deterministic fake scientific CLI script that checks ProbeLab Bridge env,
    # verifies custom API key injection, writes a result CSV artifact, and prints summary
    fake_cli = tmp_path / "mock_sci_agent.py"
    fake_cli.write_text(
        "import json, os, pathlib, sys\n"
        "prompt = sys.stdin.read()\n"
        "ws = pathlib.Path(os.environ['PROBELAB_WORKSPACE'])\n"
        "bridge = json.loads(pathlib.Path(os.environ['PROBELAB_BRIDGE_FILE']).read_text(encoding='utf-8'))\n"
        "assert bridge['api_base'] == os.environ['PROBELAB_API_URL']\n"
        "assert os.environ.get('MY_CLI_KEY') == 'sk-cli-secret-777'\n"
        "(ws / 'dft_energy.csv').write_text('step,energy_ev\\n1,-142.31\\n2,-142.89\\n', encoding='utf-8')\n"
        "print('CLI_BRIDGE_OK model=' + (sys.argv[1] if len(sys.argv) > 1 else '') + ' prompt_len=' + str(len(prompt)))\n",
        encoding="utf-8",
    )

    with TestClient(app) as client:
        health = client.get("/api/health").json()
        assert health["cli_agents"] is True and health["cli_bridge"] is True

        orig_cli = client.get("/api/config").json()["config"]["cli_agents"]
        listed = client.get("/api/cli-agents")
        assert listed.status_code == 200
        kinds = {a["kind"] for a in listed.json()["agents"]}
        assert {"claude", "codex", "opencode", "agy", "pi", "gemini"} <= kinds

        # Register custom CLI agent with its own secret API key
        custom_entry = {
            "id": "mock_sci_cli",
            "name": "Mock Science CLI",
            "kind": "custom",
            "executable": sys.executable,
            "enabled": True,
            "default_model": "sci-dft-v1",
            "models": ["sci-dft-v1"],
            "permission_mode": "workspace",
            "effort": "max",
            "role_hint": "DFT 自动化计算专家",
            "api_key": "sk-cli-secret-777",
            "api_key_env": "MY_CLI_KEY",
            "base_url": "",
            "base_url_env": "",
            "command_template": f'"{fake_cli}" {{model}}',
            "timeout_sec": 60,
            "is_local": True,
        }
        try:
            upd = client.put("/api/config", json={"cli_agents": orig_cli + [custom_entry]})
            assert upd.status_code == 200
            saved_mock = next(a for a in upd.json()["config"]["cli_agents"] if a["id"] == "mock_sci_cli")
            assert saved_mock["has_api_key"] is True
            assert "secret" not in saved_mock["api_key_preview"]

            # Re-save without api_key -> secret must remain preserved!
            custom_no_key = {k: v for k, v in custom_entry.items() if k != "api_key"}
            upd2 = client.put("/api/config", json={"cli_agents": orig_cli + [custom_no_key]})
            assert upd2.status_code == 200
            assert next(a for a in upd2.json()["config"]["cli_agents"] if a["id"] == "mock_sci_cli")["has_api_key"] is True

            # 1. Direct CLI execution in a conversation + auto-artifact discovery
            c_resp = client.post("/api/conversations", json={"title": "CLI DFT Test"})
            cid = c_resp.json()["conversation"]["id"]
            send = client.post(
                f"/api/conversations/{cid}/messages",
                json={
                    "text": "请运行 DFT 能量收敛计算并输出 CSV 结果",
                    "mode_params": {
                        "runtime_kind": "cli",
                        "cli_agent_id": "mock_sci_cli",
                        "cli_model": "sci-dft-v1",
                        "cli_effort": "max",
                        "cli_permission": "workspace",
                    },
                },
            )
            assert send.status_code == 200
            for _ in range(50):
                st = client.get(f"/api/conversations/{cid}").json()
                if not st["conversation"]["running"]:
                    break
                _time.sleep(0.1)
            amsg = next(m for m in st["messages"] if m["role"] == "assistant")
            assert "CLI_BRIDGE_OK model=sci-dft-v1" in amsg["content"]
            assert any(p.get("type") == "cli_run" and p.get("exit_code") == 0 for p in amsg["parts"])
            assert any(p.get("type") == "artifact" and p.get("path") == "dft_energy.csv" for p in amsg["parts"])

            # 2. ProbeLab Bridge APIs
            bctx = client.get(f"/api/bridge/context?project_id=default&conversation_id={cid}")
            assert bctx.status_code == 200
            assert bctx.json()["conversation"]["id"] == cid

            bart = client.post("/api/bridge/artifacts", json={"conversation_id": cid, "path": "dft_energy.csv"})
            assert bart.status_code == 200 and bart.json()["registered"] is True

            bsan = client.post("/api/bridge/privacy/sanitize", json={"text": r"分析 C:\Users\Lab\dft_energy.csv，联系 a@b.edu"})
            assert bsan.status_code == 200 and bsan.json()["total_masked"] >= 2

            # 3. Hybrid Multi-Agent Roundtable in Brainstorm Studio with >=2 live CLI participants (and <2 guard)
            from app.agents import brainstorm as _bs
            bs = _bs._save_session(
                {
                    "id": "bs_hybrid_cli_r1",
                    "project_id": "default",
                    "title": "高通量 DFT 预测界面能垒",
                    "topic": "高通量 DFT 预测界面能垒",
                    "discipline": "物理与材料科学",
                    "lens": "multi_angle",
                    "stage": "diverge",
                    "selected_direction_id": "",
                    "directions": [],
                    "literature": [],
                    "messages": [],
                    "document_md": "# Hybrid\n",
                    "created_at": _time.time(),
                    "updated_at": _time.time(),
                }
            )
            rt_single = client.post(
                f"/api/brainstorm/{bs['id']}/roundtable",
                json={"profile_ids": ["cli:mock_sci_cli"], "question": "如何降低 DFT 计算开销？", "enable_critique": False},
            )
            assert rt_single.status_code == 200
            assert rt_single.json()["roundtable"]["requires_model"] is True
            assert rt_single.json()["roundtable"]["turns"] == []

            second_cli = {**custom_entry, "id": "mock_sci_cli_2", "name": "Mock Science CLI 2"}
            client.put("/api/config", json={"cli_agents": orig_cli + [custom_entry, second_cli]})
            rt = client.post(
                f"/api/brainstorm/{bs['id']}/roundtable",
                json={"profile_ids": ["cli:mock_sci_cli", "cli:mock_sci_cli_2"], "question": "如何降低 DFT 计算开销？", "enable_critique": False},
            )
            assert rt.status_code == 200
            entries = rt.json()["roundtable"]["entries"]
            assert len(entries) == 2
            assert all(e["engine"] == "cli" and e["source"] == "live_cli" for e in entries)
            assert any("CLI_BRIDGE_OK" in e["statement"] for e in entries)

            client.delete(f"/api/brainstorm/{bs['id']}")
            client.post("/api/conversations/batch-delete", json={"ids": [cid]})

            # 4. Local-Only Privacy Firewall must block non-local CLI agent
            cloud_cli = CliAgentConfig(id="cloud_test", name="Cloud CLI", kind="custom", executable=sys.executable, is_local=False)
            import asyncio
            try:
                asyncio.run(
                    cli_agents.run_cli_agent(
                        agent=cloud_cli,
                        prompt="hello",
                        cwd=tmp_path,
                        privacy=PrivacyConfig(mode="local_only"),
                    )
                )
                assert False, "Expected PrivacyBlockedError for non-local CLI in local_only mode"
            except PrivacyBlockedError:
                pass
        finally:
            # Always restore original cli_agents list cleanly
            client.put("/api/config", json={"cli_agents": orig_cli})


def test_traycer_catalog_and_native_agent_tools(tmp_path: Path, monkeypatch):
    """Verify dynamic CLI catalog fields, Claude-Code-grade native tools, live streaming & workspace autonomy."""
    import asyncio
    import os
    import sys
    import time as _time
    from fastapi.testclient import TestClient
    from app.agents import runtime
    from app.agents.llm_client import LLMResponse, ToolCallItem
    from app.agents.tools import ToolExecutor, is_destructive_command
    from app.main import app

    # 1. Dynamic CLI catalog API exposes grouped provider models & connection status
    with TestClient(app) as client:
        res = client.get("/api/cli-agents")
        assert res.status_code == 200
        agents = res.json()["agents"]
        assert len(agents) >= 5
        for ag in agents:
            assert isinstance(ag.get("model_groups"), list)
            assert isinstance(ag.get("connected_providers"), list)
            assert "status_note" in ag
            assert "host_default_model" in ag

    # 2. Destructive command detector
    assert is_destructive_command("rm -rf /tmp/foo") is True
    assert is_destructive_command("Remove-Item -Recurse -Force C:\\temp") is True
    assert is_destructive_command("git reset --hard HEAD~1") is True
    assert is_destructive_command("python -c \"print(42)\"") is False
    assert is_destructive_command("pytest -q") is False

    # 3. ToolExecutor: glob_files, inspect_environment, update_plan, edit_file diff, streaming run_shell
    (tmp_path / "src").mkdir(parents=True, exist_ok=True)
    (tmp_path / "src" / "calc.py").write_text("x = 1\ny = 2\nprint(x + y)\n", encoding="utf-8")
    ex = ToolExecutor(tmp_path)

    async def _exercise_tools():
        g_out, g_err, _ = await ex.execute("glob_files", {"pattern": "**/*.py"})
        assert not g_err and "src/calc.py" in g_out

        env_out, env_err, _ = await ex.execute("inspect_environment", {})
        assert not env_err and "python_executable" in env_out and "cli_tools" in env_out

        p_out, p_err, _ = await ex.execute(
            "update_plan",
            {"todos": [{"id": "s1", "task": "Inspect dataset", "status": "done"}, {"id": "s2", "task": "Run simulation", "status": "in_progress"}]},
        )
        assert not p_err and len(ex.plan_todos) == 2 and ex.plan_todos[0]["status"] == "done"

        e_out, e_err, _ = await ex.execute(
            "edit_file",
            {"path": "src/calc.py", "target": "y = 2", "replacement": "y = 40"},
        )
        assert not e_err
        assert "-y = 2" in ex.last_diff and "+y = 40" in ex.last_diff

        chunks: list[str] = []

        async def _collect(delta: str) -> None:
            chunks.append(delta)

        shell_cmd = (
            "Write-Output 'LIVE_STREAM_OK'; Set-Content -Path out.txt -Value '42'"
            if os.name == "nt"
            else "echo LIVE_STREAM_OK && echo 42 > out.txt"
        )
        sh_out, sh_err, sh_arts = await ex.execute(
            "run_shell",
            {"command": shell_cmd},
            on_output=_collect,
        )
        assert not sh_err, f"run_shell failed: {sh_out}"
        assert "LIVE_STREAM_OK" in sh_out
        assert "LIVE_STREAM_OK" in "".join(chunks)
        assert any(a["path"] == "out.txt" for a in sh_arts)

    asyncio.run(_exercise_tools())

    # 4. End-to-end Native ProbeLab Agent autonomous execution in permission_mode='workspace'
    calls = {"n": 0}

    async def fake_complete_chat(*, cfg, messages, tools, usage_conversation_id, usage_project_id,
                                 on_text_delta=None, on_reasoning_delta=None, stream=True, max_tokens=8192):
        assert usage_conversation_id == cid
        assert usage_project_id == "default"
        calls["n"] += 1
        if calls["n"] == 1:
            return LLMResponse(
                text="",
                tool_calls=[
                    ToolCallItem(
                        id="tc_plan",
                        name="update_plan",
                        arguments={"todos": [{"id": "t1", "task": "Run Python verification", "status": "in_progress"}]},
                    ),
                    ToolCallItem(
                        id="tc_py",
                        name="run_python",
                        arguments={"code": "print('NATIVE_AGENT_AUTONOMOUS_42')\nopen('native_out.csv','w').write('a,b\\n1,2\\n')"},
                    ),
                ],
                finish_reason="tool_calls",
            )
        return LLMResponse(text="本机自主终端验证完成：已生成 `native_out.csv`。", tool_calls=[], finish_reason="stop")

    monkeypatch.setattr(runtime, "complete_chat", fake_complete_chat)
    with TestClient(app) as client:
        orig_cfg = client.get("/api/config").json()["config"]
        # Use local Ollama-like URL so test needs no real API key
        client.put("/api/config", json={"chat": {"base_url": "http://127.0.0.1:11434/v1", "model": "mock-native"}})
        cid = None
        try:
            conv = client.post(
                "/api/conversations",
                json={"project_id": "default", "title": "Native Agent Test", "workspace_mode": "chat"},
            ).json()["conversation"]
            cid = conv["id"]
            send = client.post(
                f"/api/conversations/{cid}/messages",
                json={
                    "text": "请规划步骤并直接执行 Python 生成 native_out.csv",
                    "mode_params": {"permission_mode": "workspace"},
                },
            )
            assert send.status_code == 200
            for _ in range(50):
                st = client.get(f"/api/conversations/{cid}").json()
                if not st["conversation"]["running"]:
                    break
                _time.sleep(0.1)
            amsg = next(m for m in st["messages"] if m["role"] == "assistant")
            assert "native_out.csv" in amsg["content"]
            assert any(p.get("type") == "agent_plan" and len(p.get("todos") or []) == 1 for p in amsg["parts"])
            assert any(p.get("type") == "tool" and p.get("name") == "run_python" and p.get("status") == "done" and "NATIVE_AGENT_AUTONOMOUS_42" in (p.get("output") or "") for p in amsg["parts"])
            assert any(p.get("type") == "artifact" and p.get("path") == "native_out.csv" for p in amsg["parts"])
        finally:
            if cid:
                client.post("/api/conversations/batch-delete", json={"ids": [cid]})
            client.put("/api/config", json={"chat": {"base_url": orig_cfg["chat"]["base_url"], "model": orig_cfg["chat"]["model"]}})


def test_round3_paper_studio_2_figures_vision_audit_and_bibtex(tmp_path: Path, monkeypatch):
    """End-to-end verification for Paper Studio 2.0: Figure Manager (PNG/TIFF/SVG + CSV),
    Privacy-Shielded Vision FDV, Joint Results LaTeX Drafting, Independent Review Auditor,
    BibTeX Hallucination Checker, and Submission ZIP export."""
    import asyncio
    import io
    import json
    import zipfile
    from fastapi.testclient import TestClient
    from PIL import Image
    from app.agents import paper_audit, paper_studio
    from app.agents.llm_client import LLMResponse
    from app.main import app

    def _make_img_bytes(fmt: str, size=(1200, 800)) -> bytes:
        im = Image.new("RGB", size, color=(34, 139, 134))
        buf = io.BytesIO()
        im.save(buf, format=fmt, dpi=(300, 300))
        return buf.getvalue()

    png_bytes = _make_img_bytes("PNG", (1200, 800))
    tiff_bytes = _make_img_bytes("TIFF", (1800, 900))
    svg_bytes = (
        b'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 500">'
        b'<rect width="800" height="500" fill="#ffffff"/>'
        b'<text x="40" y="60">Overpotential (mV)</text></svg>'
    )
    csv_bytes = b"method,f1_score,latency_ms\nBaseline,88.6,45.2\nProbeNet,94.2,18.5\n"

    with TestClient(app) as client:
        orig_cfg = client.get("/api/config").json()["config"]
        paper_id = None
        try:
            # 1. Create persistent manuscript project on a 2-column top venue (ACL)
            created = client.post(
                "/api/papers",
                json={
                    "project_id": "default",
                    "title": "Equivariant Graph Surrogates for Electrocatalysis",
                    "venue_id": "acl-2027-arr",
                    "authors": "Anonymous Submission",
                    "abstract_notes": "ProbeNet reaches 94.2% F1 compared to 88.6% baseline.",
                },
            )
            assert created.status_code == 200
            paper = created.json()["paper"]
            paper_id = paper["id"]
            assert paper["two_column"] is True
            assert "\\documentclass[11pt,twocolumn]{article}" in paper["manuscript_tex"]

            # 2. Batch upload PNG + TIFF (auto PNG preview + double-column span) + SVG
            up1 = client.post(
                f"/api/papers/{paper_id}/figures",
                files={"file": ("perf_curve.png", png_bytes, "image/png")},
                data={"title": "Main Performance Curve"},
            )
            assert up1.status_code == 200
            fig1 = up1.json()["figure"]
            assert fig1["order_index"] == 1 and fig1["label"] == "fig:perf_curve"
            assert fig1["width_px"] == 1200 and fig1["dpi"] == 300

            up2 = client.post(
                f"/api/papers/{paper_id}/figures",
                files={"file": ("ablation_wide.tiff", tiff_bytes, "image/tiff")},
                data={"title": "Wide Multi-Panel Ablation"},
            )
            assert up2.status_code == 200
            fig2 = up2.json()["figure"]
            assert fig2["order_index"] == 2
            assert fig2["preview_path"].endswith(".png")
            assert fig2["layout_span"] == "double"
            assert "\\begin{figure*}[t]" in fig2["latex_snippet"]

            up3 = client.post(
                f"/api/papers/{paper_id}/figures",
                files={"file": ("architecture.svg", svg_bytes, "image/svg+xml")},
            )
            assert up3.status_code == 200
            fig3 = up3.json()["figure"]
            assert fig3["order_index"] == 3 and fig3["file_kind"] == "svg"

            # Verify preview asset serves cleanly for TIFF
            asset_resp = client.get(f"/api/papers/{paper_id}/figures/{fig2['id']}/asset?preview=true")
            assert asset_resp.status_code == 200 and len(asset_resp.content) > 100

            # 3. Reorder Fig 1..3 cleanly
            reord = client.post(
                f"/api/papers/{paper_id}/figures/reorder",
                json={"ordered_ids": [fig2["id"], fig1["id"], fig3["id"]]},
            )
            assert reord.status_code == 200
            order_map = {f["id"]: f["order_index"] for f in reord.json()["paper"]["figures"]}
            assert order_map == {fig2["id"]: 1, fig1["id"]: 2, fig3["id"]: 3}

            # 4. Attach raw CSV ground truth & verify extracted stats + numeric pool
            csv_up = client.post(
                f"/api/papers/{paper_id}/figures/{fig1['id']}/data",
                files={"file": ("results.csv", csv_bytes, "text/csv")},
            )
            assert csv_up.status_code == 200
            ds = csv_up.json()["figure"]["data_summary"]
            assert ds["row_count"] == 2
            assert 94.2 in ds["ground_truth_numbers"] and 88.6 in ds["ground_truth_numbers"]

            # 5. Update subfigures (a/b/c) & verify LaTeX caption auto-includes panels
            patch_f = client.patch(
                f"/api/papers/{paper_id}/figures/{fig1['id']}",
                json={
                    "caption": "Quantitative comparison on catalyst benchmark.",
                    "subfigures": [
                        {"panel": "a", "title": "F1 Comparison", "finding": "ProbeNet achieves 94.2% vs 88.6%"},
                        {"panel": "b", "title": "Inference Speed", "finding": "18.5 ms vs 45.2 ms"},
                    ],
                    "key_findings": ["ProbeNet achieves 94.2% F1 with 18.5 ms latency."],
                },
            )
            assert patch_f.status_code == 200
            assert "\\textbf{(a)}" in patch_f.json()["figure"]["latex_snippet"]

            # 6. Privacy Shield local_only must block cloud Vision API!
            client.put(
                "/api/config",
                json={
                    "chat": {"base_url": "https://api.openai.com/v1", "api_key": "sk-test-dummy", "model": "gpt-4o"},
                    "privacy": {"mode": "local_only"},
                },
            )
            blocked_vis = client.post(f"/api/papers/{paper_id}/figures/{fig1['id']}/analyze", json={})
            assert blocked_vis.status_code == 403

            # 7. Mocked Vision FDV analysis succeeds under shield mode + auto-populates fig3
            client.put(
                "/api/config",
                json={
                    "chat": {"base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5vl"},
                    "privacy": {"mode": "shield"},
                },
            )

            async def fake_vision_and_draft(*, cfg, messages, tools=None, stream=False, max_tokens=2000, **kw):
                sys_txt = str(messages[0].get("content") or "")
                if "visualization analyst" in sys_txt:
                    return LLMResponse(
                        text=json.dumps(
                            {
                                "chart_type": "Multi-panel Ablation Chart",
                                "axes_and_units": ["Method", "F1 (%)"],
                                "panels": [{"panel": "a", "title": "Ablation", "finding": "Equivariance adds +5.6% F1"}],
                                "key_trends": ["Steady gain across all catalyst families"],
                                "quantitative_findings": ["Equivariance raises F1 from 88.6% to 94.2%."],
                                "suggested_caption": "Ablation study of equivariant message passing layers.",
                                "quality_warnings": [],
                            }
                        )
                    )
                if "LaTeX writer" in sys_txt:
                    return LLMResponse(
                        text=(
                            "\\subsection{Main Benchmark Results}\n"
                            "As illustrated in Figure~\\ref{fig:perf_curve} and Figure~\\ref{fig:ablation_wide}, "
                            "ProbeNet reaches 94.2\\% F1 at 18.5 ms latency, outperforming Baseline (88.6\\%).\n"
                        )
                    )
                return LLMResponse(
                    text=json.dumps(
                        {
                            "verdict": "Minor Revision",
                            "scores": {"originality": 8, "soundness": 8, "rigor": 7, "clarity": 9, "reproducibility": 8},
                            "summary": "Solid empirical grounding; fix ungrounded claims.",
                            "major_issues": ["Verify 73.91% claim on line 40."],
                            "minor_issues": ["Add error bars to Fig. 2."],
                            "revision_checklist": ["Remove ungrounded 73.91% metric."],
                        }
                    )
                )

            monkeypatch.setattr(paper_studio, "complete_chat", fake_vision_and_draft)
            monkeypatch.setattr(paper_audit, "complete_chat", fake_vision_and_draft)

            vis_res = client.post(f"/api/papers/{paper_id}/figures/{fig2['id']}/analyze", json={"apply_suggestions": True})
            assert vis_res.status_code == 200
            assert vis_res.json()["analysis"]["chart_type"] == "Multi-panel Ablation Chart"
            assert "Ablation study" in vis_res.json()["figure"]["caption"]

            # 8. Multimodal Joint Results & Discussion Drafting
            draft_res = client.post(f"/api/papers/{paper_id}/draft", json={"mode": "results_discussion"})
            assert draft_res.status_code == 200
            tex_out = draft_res.json()["manuscript_tex"]
            assert "\\ref{fig:perf_curve}" in tex_out
            assert "\\label{fig:perf_curve}" in tex_out
            assert "\\begin{figure*}[t]" in tex_out

            # 9. Independent Review Auditor catches ungrounded number, StatCheck p>1, dangling ref & cite
            #    while ignoring derived CSV gains (+5.6%), LaTeX dimensions (2.5mm), and version tokens (GPT-4.1)
            poisoned_tex = tex_out.replace(
                "\\end{document}",
                "\nUsing GPT-4.1 with 2.5mm spacing, ProbeNet improves by 5.6\\% (Figure~\\ref{fig:missing_panel}), "
                "accuracy reached 108.4\\% with 73.91\\% gain (p = 1.45) \\cite{ghost2099}.\n\\end{document}",
            )
            client.patch(f"/api/papers/{paper_id}", json={"manuscript_tex": poisoned_tex})
            rev_res = client.post(f"/api/papers/{paper_id}/review", json={})
            assert rev_res.status_code == 200
            det = rev_res.json()["report"]["deterministic"]
            assert "fig:missing_panel" in det["dangling_fig_refs"]
            assert "ghost2099" in det["dangling_cites"]
            ungrounded_vals = [x["value"] for x in det["ungrounded_numbers"]]
            assert any("73.91" in v for v in ungrounded_vals)
            assert not any("5.6" in v for v in ungrounded_vals), f"Derived CSV gain +5.6% should be grounded: {ungrounded_vals}"
            assert not any("4.1" in v or "2.5" in v for v in ungrounded_vals), f"Version/dimension tokens false-flagged: {ungrounded_vals}"
            assert any(x["code"] == "IMPOSSIBLE_P_VALUE" for x in det["stat_sanity_issues"])
            assert any(x["code"] == "IMPOSSIBLE_PERCENTAGE" for x in det["stat_sanity_issues"])
            assert rev_res.json()["report"]["peer_review"]["verdict"] == "Minor Revision"

            # 10. BibTeX Hallucination, Mismatch & Retraction Verifier including "Last, First" author parsing
            sample_bib = (
                "@article{real2024,\n  title = {{Attention Mechanisms}},\n  author = {Smith, Alice and Doe, Jane},\n  year = {2024},\n  doi = {10.1000/real}\n}\n\n"
                "@article{wrongyear2021,\n  title = {{Graph Catalysts}},\n  author = {Bob Lee},\n  year = {2021},\n  doi = {10.1000/wrong}\n}\n\n"
                "@article{retracted2022,\n  title = {{Bad Superconductor}},\n  author = {Eve Chen},\n  year = {2022},\n  doi = {10.1000/retract}\n}\n\n"
                "@article{fake2025,\n  title = {{Completely Fabricated Title}},\n  author = {Nobody},\n  year = {2025}\n}\n"
            )

            async def fake_bib_lookup(doi: str, title: str):
                if doi == "10.1000/real":
                    return {"source": "CrossRef", "title": "Attention Mechanisms", "authors": ["Alice Smith"], "year": "2024", "venue": "NeurIPS", "doi": "10.1000/real", "retracted": False}
                if doi == "10.1000/wrong":
                    return {"source": "CrossRef", "title": "Graph Catalysts", "authors": ["Bob Lee"], "year": "2023", "venue": "JACS", "doi": "10.1000/wrong", "retracted": False}
                if doi == "10.1000/retract":
                    return {"source": "OpenAlex", "title": "Bad Superconductor", "authors": ["Eve Chen"], "year": "2022", "venue": "Nature", "doi": "10.1000/retract", "retracted": True}
                return None

            bib_rep = asyncio.run(
                paper_audit.verify_bibtex_entries(sample_bib, poisoned_tex, lookup_fn=fake_bib_lookup)
            )
            assert bib_rep["counts"] == {"total": 4, "verified": 1, "mismatch": 1, "retracted": 1, "fabricated": 1}
            assert "ghost2099" in bib_rep["missing_in_bib"]
            mismatch_entry = next(e for e in bib_rep["entries"] if e["key"] == "wrongyear2021")
            assert "2023" in mismatch_entry["fixed_bibtex"]

            # 11. Label uniqueness, automatic \label/\ref propagation, metadata sync & SVG CSP sandbox
            svg_asset = client.get(f"/api/papers/{paper_id}/figures/{fig3['id']}/asset?preview=true")
            assert svg_asset.status_code == 200
            assert svg_asset.headers.get("content-security-policy") == "sandbox"
            assert svg_asset.headers.get("x-content-type-options") == "nosniff"

            dup_lbl = client.patch(f"/api/papers/{paper_id}/figures/{fig3['id']}", json={"label": "fig:perf_curve"})
            assert dup_lbl.status_code == 400

            ren = client.patch(f"/api/papers/{paper_id}/figures/{fig1['id']}", json={"label": "fig:main_f1"})
            assert ren.status_code == 200
            ren_tex = ren.json()["paper"]["manuscript_tex"]
            assert "\\ref{fig:main_f1}" in ren_tex and "\\label{fig:main_f1}" in ren_tex
            assert "\\ref{fig:perf_curve}" not in ren_tex

            meta_sync = client.patch(f"/api/papers/{paper_id}", json={"two_column": False, "title": "Updated Catalyst Study"})
            assert meta_sync.status_code == 200
            synced_tex = meta_sync.json()["paper"]["manuscript_tex"]
            assert "\\documentclass[11pt]{article}" in synced_tex
            assert "\\title{Updated Catalyst Study}" in synced_tex

            # 12. Sandboxed Conversation Handoff copies main.tex, figures/*, and data/* into <conv.cwd>/paper/
            handoff_cid = None
            try:
                ho = client.post(f"/api/papers/{paper_id}/handoff-conversation")
                assert ho.status_code == 200
                ho_data = ho.json()
                handoff_cid = ho_data["conversation"]["id"]
                assert ho_data["paper"]["linked_conversation_id"] == handoff_cid
                assert "paper/main.tex" in ho_data["copied_files"]
                assert any(p.startswith("paper/figures/") for p in ho_data["copied_files"])
                assert any(p.startswith("paper/data/") for p in ho_data["copied_files"])
                conv_dir = Path(ho_data["conversation"]["cwd"])
                assert (conv_dir / "paper" / "main.tex").is_file()
            finally:
                if handoff_cid:
                    client.post("/api/conversations/batch-delete", json={"ids": [handoff_cid]})

            # 13. Deleting fig3 removes its disk file so it does NOT leak into Submission ZIP
            paper_cwd = Path(meta_sync.json()["paper"]["cwd"])
            fig3_disk = paper_cwd / fig3["file_path"]
            assert fig3_disk.is_file()
            del_f3 = client.delete(f"/api/papers/{paper_id}/figures/{fig3['id']}")
            assert del_f3.status_code == 200 and not fig3_disk.exists()

            # 14. Submission ZIP export contains main.tex, active figures, data, manifest & README (and NO deleted fig3)
            z_resp = client.get(f"/api/papers/{paper_id}/export-zip")
            assert z_resp.status_code == 200
            with zipfile.ZipFile(io.BytesIO(z_resp.content)) as zf:
                names = set(zf.namelist())
                assert "main.tex" in names
                assert "references.bib" in names
                assert "paper_manifest.json" in names
                assert "README_compile.txt" in names
                assert fig3["file_path"] not in names
                assert any(n.startswith("figures/") and n.endswith(".png") for n in names)
                assert any(n.startswith("data/") and n.endswith(".csv") for n in names)

            # 15. Deleting paper project cleans up its local paper_studio directory
            del_p = client.delete(f"/api/papers/{paper_id}")
            assert del_p.status_code == 200 and del_p.json()["deleted"] is True
            assert not paper_cwd.exists()
            paper_id = None
        finally:
            if paper_id:
                client.delete(f"/api/papers/{paper_id}")
            client.put(
                "/api/config",
                json={
                    "chat": {"base_url": orig_cfg["chat"]["base_url"], "model": orig_cfg["chat"]["model"]},
                    "privacy": {"mode": orig_cfg["privacy"]["mode"]},
                },
            )


def test_round4_project_pipeline_and_knowledge_metabolism(monkeypatch):
    """Round 4: Scientify x Novix 6-stage Project Pipeline & Continuous Knowledge Metabolism."""
    import io
    import json
    import shutil
    from PIL import Image
    from app import storage
    from app.agents import paper_audit, project_hub
    from app.agents.llm_client import LLMResponse

    with TestClient(app) as client:
        orig_cfg = client.get("/api/config").json()["config"]
        pid = None
        bs_id = None
        cid = None
        paper_id = None
        proj_cwd = None
        try:
            # 1. Create an isolated project for clean testing
            proj_res = client.post("/api/projects", json={"name": "R4 Epistemic Pipeline Lab"})
            assert proj_res.status_code == 200
            proj = proj_res.json()["project"]
            pid = proj["id"]
            proj_cwd = Path(proj["cwd"])

            # 2. Seed Brainstorm (real saved session), Conversation (failed + succeeded tool + literature), and Paper Figure+CSV
            from app.agents import brainstorm as _bs
            bs = _bs._save_session(
                {
                    "id": f"bs_r4_{pid}",
                    "project_id": pid,
                    "title": "Catalyst equivariance scaling",
                    "topic": "Catalyst equivariance scaling",
                    "discipline": "Chemistry",
                    "lens": "multi_angle",
                    "stage": "diverge",
                    "selected_direction_id": "",
                    "directions": [
                        {
                            "id": "d_r4_1",
                            "letter": "A",
                            "title": "Equivariant Scaling Hypothesis",
                            "angle": "Mechanism",
                            "hypothesis": "Spherical harmonics reduce sample complexity.",
                            "method": "Controlled benchmark across 4 catalyst families.",
                            "literature_gap": "Limited OOD tests.",
                            "critique": "Need matched parameter budget baseline comparison.",
                            "next_step": "Run baseline benchmark.",
                            "novelty": 8,
                            "feasibility": 8,
                            "impact": 8,
                            "elo": 1240,
                            "evolved_from": [],
                        }
                    ],
                    "literature": [],
                    "messages": [],
                    "document_md": "# R4 Seed\n",
                    "created_at": 1.0,
                    "updated_at": 1.0,
                }
            )
            bs_id = bs["id"]
            first_dir_id = bs["directions"][0]["id"]
            sel_res = client.post(f"/api/brainstorm/{bs_id}/select", json={"direction_id": first_dir_id})
            assert sel_res.status_code == 200

            conv_res = client.post(
                "/api/conversations",
                json={"title": "DFT Stability Benchmark", "project_id": pid, "workspace_mode": "focused"},
            )
            assert conv_res.status_code == 200
            cid = conv_res.json()["conversation"]["id"]
            parts = [
                {
                    "id": "t_fail",
                    "type": "tool",
                    "name": "run_python",
                    "input": {"code": "import non_existent_dft"},
                    "output": "Traceback (most recent call last):\nModuleNotFoundError: No module named 'non_existent_dft'",
                    "error": True,
                },
                {
                    "id": "t_ok",
                    "type": "tool",
                    "name": "run_python",
                    "input": {"code": "print('MAE=0.0312 eV, R2=0.9642')"},
                    "output": "MAE=0.0312 eV, R2=0.9642\nExit code: 0",
                    "error": False,
                },
                {
                    "id": "t_lit",
                    "type": "sources",
                    "result": {
                        "papers": [
                            {
                                "title": "Equivariant Graph Neural Networks for Catalysis",
                                "authors": ["Alice Zhang", "Bob Li"],
                                "year": 2024,
                                "venue": "Nature Catalysis",
                                "doi": "10.1038/s41929-024-00001-x",
                                "abstract": "Equivariant message passing cuts adsorption energy MAE by 32%.",
                            }
                        ]
                    },
                },
            ]
            storage.add_message(cid, "assistant", "Completed initial DFT run.", parts=parts)
            turn_stats = project_hub.metabolize_conversation_turn(
                project_id=pid,
                conversation_id=cid,
                conversation_title="DFT Stability Benchmark",
                parts=parts,
            )
            assert turn_stats["created"] == 3

            p_res = client.post(
                "/api/papers",
                json={"project_id": pid, "title": "Equivariant Catalysis", "venue_id": "neurips_2026"},
            )
            assert p_res.status_code == 200
            paper_id = p_res.json()["paper"]["id"]
            buf = io.BytesIO()
            Image.new("RGB", (600, 400), color=(22, 90, 180)).save(buf, format="PNG")
            fig_up = client.post(
                f"/api/papers/{paper_id}/figures",
                files={"file": ("scaling.png", buf.getvalue(), "image/png")},
                data={"title": "Scaling Curve", "caption": "MAE drops to 0.0312 eV."},
            )
            assert fig_up.status_code == 200
            fig_id = fig_up.json()["figure"]["id"]
            csv_up = client.post(
                f"/api/papers/{paper_id}/figures/{fig_id}/data",
                files={"file": ("mae.csv", b"Model,MAE,R2\nBaseline,0.052,0.912\nEquivNet,0.0312,0.9642\n", "text/csv")},
            )
            assert csv_up.status_code == 200

            # 3. Full deterministic metabolism across all project artifacts + idempotent dedup check
            #    ALL auto-harvested items MUST land in candidate/pending until explicitly approved!
            met1 = client.post(f"/api/projects/{pid}/knowledge/metabolize")
            assert met1.status_code == 200
            s1 = met1.json()["stats"]
            assert s1["total_active"] == 0
            assert s1["total_candidates"] >= 5
            assert (proj_cwd / "knowledge_metabolism.md").is_file()

            met2 = client.post(f"/api/projects/{pid}/knowledge/metabolize")
            assert met2.status_code == 200
            assert met2.json()["stats"]["created"] == 0, "Repeat metabolism must deduplicate via SHA-256 fingerprint"

            k_cands = client.get(f"/api/projects/{pid}/knowledge?status=candidate").json()["cards"]
            assert {"method_decision", "failure_lesson", "literature_evidence", "verified_finding"}.issubset({c["card_type"] for c in k_cands})
            # Explicitly approve the method_decision, literature_evidence, and tool failure_lesson cards
            for ctype in ("method_decision", "literature_evidence", "failure_lesson"):
                cand = next(c for c in k_cands if c["card_type"] == ctype)
                appr = client.post(
                    f"/api/projects/{pid}/knowledge/{cand['id']}/review",
                    json={"decision": "confirm", "reason": "人工复核确认纳入活跃记忆"},
                )
                assert appr.status_code == 200
            k_all = client.get(f"/api/projects/{pid}/knowledge").json()["cards"]
            assert {"method_decision", "failure_lesson", "literature_evidence"}.issubset({c["card_type"] for c in k_all})
            fail_card = next(c for c in k_all if c["card_type"] == "failure_lesson")
            assert fail_card["avoid_rule"], "Failure lesson must carry a negative constraint avoid_rule"

            # 4. Inspect 6-stage Pipeline state + Submission Checklist auto-checks
            pipe_res = client.get(f"/api/projects/{pid}/pipeline")
            assert pipe_res.status_code == 200
            pipe = pipe_res.json()["pipeline"]
            assert [s["id"] for s in pipe["stages"]] == [
                "ideation",
                "literature",
                "experiments",
                "figures",
                "manuscript",
                "submission",
            ]
            assert pipe["overall_progress"] > 0
            stage_map = {s["id"]: s for s in pipe["stages"]}
            assert stage_map["ideation"]["status"] == "completed"
            assert stage_map["figures"]["status"] == "completed"
            anon_item = next(c for c in pipe["checklist"] if c["id"] == "anon_check")
            assert anon_item["auto_verified"] is True

            # 5. Persist goal, venue, manual stage override, checklist tick, and auto_inject toggle
            patch_pipe = client.patch(
                f"/api/projects/{pid}/pipeline",
                json={
                    "goal": "Achieve <0.03 eV adsorption MAE and submit to NeurIPS",
                    "target_venue_id": "neurips_2026",
                    "stage_overrides": {"experiments": {"status": "completed", "note": "5-seed validation done"}},
                    "checklist": [{"id": "privacy_sanitized", "checked": True, "note": "Verified"}],
                    "auto_inject_knowledge": False,
                },
            )
            assert patch_pipe.status_code == 200
            p_upd = patch_pipe.json()["pipeline"]
            assert p_upd["goal"] == "Achieve <0.03 eV adsorption MAE and submit to NeurIPS"
            assert p_upd["auto_inject_knowledge"] is False
            assert next(s for s in p_upd["stages"] if s["id"] == "experiments")["status"] == "completed"
            assert next(c for c in p_upd["checklist"] if c["id"] == "privacy_sanitized")["checked"] is True
            assert project_hub.build_knowledge_context(pid, target="chat") == ""

            # Re-enable auto_inject and check cross-session prompt injection + Paper Audit ground-truth integration
            client.patch(f"/api/projects/{pid}/pipeline", json={"auto_inject_knowledge": True})
            manual_card = client.post(
                f"/api/projects/{pid}/knowledge",
                json={
                    "card_type": "verified_finding",
                    "title": "Cross-batch Catalyst Generalization",
                    "summary": "Held-out OOD benchmark reaches 97.83% accuracy across 4 catalyst families.",
                    "pinned": True,
                    "confidence": 0.95,
                },
            )
            assert manual_card.status_code == 200
            pinned_id = manual_card.json()["card"]["id"]

            ctx_bs = project_hub.build_knowledge_context(pid, target="brainstorm")
            assert "Cross-batch Catalyst Generalization" in ctx_bs
            assert "避坑" in ctx_bs

            paper_obj = storage.get_paper_project(paper_id)
            assert paper_obj is not None
            _, gt_floats = paper_audit._collect_ground_truth_numbers(paper_obj, paper_obj.get("figures") or [])
            assert any(abs(n - 97.83) < 1e-3 for n in gt_floats), f"Paper audit should trust active finding metrics: {gt_floats}"

            # 6. Privacy Shield local_only blocks cloud LLM distillation (403); shield + mocked LLM synthesizes & supersedes
            client.put(
                "/api/config",
                json={
                    "chat": {"base_url": "https://api.openai.com/v1", "api_key": "sk-test-dummy", "model": "gpt-4o"},
                    "privacy": {"mode": "local_only"},
                },
            )
            blocked = client.post(f"/api/projects/{pid}/knowledge/distill", json={})
            assert blocked.status_code == 403

            client.put(
                "/api/config",
                json={
                    "chat": {"base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5"},
                    "privacy": {"mode": "shield"},
                },
            )
            unpinned_card = next(c for c in k_all if not c.get("pinned") and c["id"] != pinned_id)

            async def fake_distill_llm(*, cfg, messages, tools=None, stream=False, max_tokens=1600, **kw):
                return LLMResponse(
                    text=json.dumps(
                        {
                            "syntheses": [
                                {
                                    "card_type": "verified_finding",
                                    "title": "Synthesized Equivariant Catalysis Conclusion",
                                    "summary": "Equivariant GNN reduces MAE to 0.0312 eV with 97.83% OOD accuracy.",
                                    "avoid_rule": "",
                                    "confidence": 0.93,
                                    "tags": ["synthesis"],
                                }
                            ],
                            "superseded_ids": [unpinned_card["id"], pinned_id],
                            "brief": "Merged redundant findings and preserved pinned conclusions.",
                        }
                    )
                )

            monkeypatch.setattr(project_hub, "complete_chat", fake_distill_llm)
            distill_res = client.post(f"/api/projects/{pid}/knowledge/distill", json={})
            assert distill_res.status_code == 200
            d_stats = distill_res.json()["stats"]
            assert d_stats["distilled_mode"] == "llm_hybrid", f"Unexpected distill stats: {d_stats}"
            assert d_stats["new_syntheses"] == 1
            # Pending synthesized finding MUST NOT prematurely supersede original active evidence!
            assert d_stats["superseded_ids"] == []
            assert unpinned_card["id"] in d_stats["suggested_superseded_ids"]
            assert pinned_id not in d_stats["suggested_superseded_ids"]
            assert storage.get_knowledge_card(unpinned_card["id"])["status"] == "active"
            assert storage.get_knowledge_card(pinned_id)["status"] == "active"

            # Synthesized conclusion starts as candidate and enters ledger only after dedicated confirmation
            synth_cands = client.get(f"/api/projects/{pid}/knowledge?status=candidate").json()["cards"]
            synth_card = next(c for c in synth_cands if c["title"] == "Synthesized Equivariant Catalysis Conclusion")
            assert synth_card["status"] == "candidate"
            assert synth_card["verification_source"] == "auto_distill"

            ledger_before = client.get(f"/api/projects/{pid}/knowledge/ledger")
            assert ledger_before.status_code == 200
            assert "ProbeLab Project Knowledge Metabolism Ledger" in ledger_before.text
            assert "Synthesized Equivariant Catalysis Conclusion" not in ledger_before.text

            confirm_synth = client.post(
                f"/api/projects/{pid}/knowledge/{synth_card['id']}/review",
                json={"decision": "confirm", "reason": "核对多会话指标一致，确认纳入台账"},
            )
            assert confirm_synth.status_code == 200
            assert confirm_synth.json()["card"]["status"] == "active"

            # 7. Export Markdown knowledge ledger after confirmation
            ledger = client.get(f"/api/projects/{pid}/knowledge/ledger")
            assert ledger.status_code == 200
            assert "ProbeLab Project Knowledge Metabolism Ledger" in ledger.text
            assert "Synthesized Equivariant Catalysis Conclusion" in ledger.text

            # 8. Round 4.5 Hardening Checks:
            # 8a. Non-existent project returns 404; cross-project card mutation returns 404; bad enum returns 400
            assert client.get("/api/projects/nonexistent_proj_xyz/pipeline").status_code == 404
            assert client.get("/api/projects/nonexistent_proj_xyz/knowledge").status_code == 404
            assert client.patch(f"/api/projects/default/knowledge/{pinned_id}", json={"title": "Hijack"}).status_code == 404
            assert client.patch(f"/api/projects/{pid}/knowledge/{pinned_id}", json={"status": "bogus"}).status_code == 400

            # 8b. Inline card edit recomputes quantitative metrics automatically
            edit_res = client.patch(
                f"/api/projects/{pid}/knowledge/{pinned_id}",
                json={"summary": "Updated OOD accuracy is 98.45% with 0.0241 eV MAE."},
            )
            assert edit_res.status_code == 200
            edited_metrics = edit_res.json()["card"]["metrics"]
            assert 98.45 in edited_metrics and 0.0241 in edited_metrics

            # 8c. Transparent live context preview endpoint honors target & auto_inject flag
            ctx_resp = client.get(f"/api/projects/{pid}/knowledge/context?target=paper&max_chars=1800")
            assert ctx_resp.status_code == 200
            ctx_json = ctx_resp.json()
            assert ctx_json["target"] == "paper"
            assert ctx_json["auto_inject_knowledge"] is True
            assert ctx_json["char_count"] == len(ctx_json["context"]) and ctx_json["char_count"] > 40
            assert "Cross-batch Catalyst Generalization" in ctx_json["context"]

            # 8d. Partial checklist patch preserves other items' auto_verified & supports reset + main.pdf auto-verify
            paper_cwd = Path(storage.get_paper_project(paper_id)["cwd"])
            (paper_cwd / "main.pdf").write_bytes(b"%PDF-1.4\n%%EOF\n")
            p_pdf = client.patch(
                f"/api/projects/{pid}/pipeline",
                json={"checklist": [{"id": "privacy_sanitized", "checked": True, "note": "Audited"}]},
            ).json()["pipeline"]
            zip_item = next(c for c in p_pdf["checklist"] if c["id"] == "zip_compiled")
            priv_item = next(c for c in p_pdf["checklist"] if c["id"] == "privacy_sanitized")
            assert zip_item["auto_verified"] is True and zip_item["checked"] is True
            assert priv_item["manual_override"] is True and priv_item["checked"] is True
            # Resetting privacy_sanitized clears manual_override back to auto state (False)
            p_rst = client.patch(
                f"/api/projects/{pid}/pipeline",
                json={"checklist": [{"id": "privacy_sanitized", "reset": True}]},
            ).json()["pipeline"]
            priv_after = next(c for c in p_rst["checklist"] if c["id"] == "privacy_sanitized")
            assert priv_after["manual_override"] is False and priv_after["checked"] is False

            # 8e. High-SNR Brainstorm critique cap (<=1 brainstorm failure_lesson candidate per session) + Roundtable metabolism
            bs_fail_cards = [
                c for c in storage.list_knowledge_cards(pid, card_type="failure_lesson", status="all")
                if c.get("source_type") == "brainstorm"
            ]
            assert len(bs_fail_cards) <= 1, f"Brainstorm critique should stay focused on selected/top direction: {bs_fail_cards}"
            rt_stats = project_hub.metabolize_roundtable_result(
                project_id=pid,
                conversation_id=cid,
                title="Equivariance Scaling Council",
                result={
                    "live_count": 2,
                    "entries": [{"name": "DeepSeek", "status": "done", "source": "live_model"}, {"name": "Claude", "status": "done", "source": "live_model"}],
                    "synthesis": "Both models agree that L=2 spherical harmonics cut error to 0.028 eV with 2.1x lower latency.",
                },
            )
            assert rt_stats["created"] == 1
            rt_cand = next(
                c for c in storage.list_knowledge_cards(pid, status="candidate")
                if c["title"].startswith("圆桌共识：Equivariance Scaling Council")
            )
            assert rt_cand["review_state"] == "pending"
        finally:
            if paper_id:
                client.delete(f"/api/papers/{paper_id}")
            if bs_id:
                client.delete(f"/api/brainstorm/{bs_id}")
            if cid:
                client.post("/api/conversations/batch-delete", json={"ids": [cid]})
            if pid:
                with storage.get_conn() as conn:
                    conn.execute("DELETE FROM knowledge_cards WHERE project_id=?", (pid,))
                    conn.execute("DELETE FROM project_pipelines WHERE project_id=?", (pid,))
                    conn.execute("DELETE FROM projects WHERE id=?", (pid,))
            if proj_cwd and proj_cwd.exists():
                shutil.rmtree(proj_cwd, ignore_errors=True)
            client.put(
                "/api/config",
                json={
                    "chat": {"base_url": orig_cfg["chat"]["base_url"], "model": orig_cfg["chat"]["model"]},
                    "privacy": {"mode": orig_cfg["privacy"]["mode"]},
                },
            )


def test_round5a_alma_harness_shell(monkeypatch):
    """Round 5A: Alma-inspired dual dispatch monitor, @-references, context ring, steer, side-chat, and changes diff."""
    import shutil
    from app import storage
    from app.agents import harness
    from app.agents.llm_client import LLMResponse
    from app.sse.bus import event_bus

    with TestClient(app) as client:
        orig_cfg = client.get("/api/config").json()["config"]
        pid = None
        cid = None
        proj_cwd = None
        try:
            proj = client.post("/api/projects", json={"name": "R5A Harness Lab"}).json()["project"]
            pid = proj["id"]
            proj_cwd = Path(proj["cwd"])

            conv = client.post("/api/conversations", json={"title": "R5A Main Experiment", "project_id": pid}).json()["conversation"]
            cid = conv["id"]

            # 1. Thread metadata merge (pinned, favorite, thread_status) preserves prior keys
            p1 = client.patch(f"/api/conversations/{cid}", json={"metadata": {"pinned": True, "favorite": True}})
            assert p1.status_code == 200
            p2 = client.patch(f"/api/conversations/{cid}", json={"metadata": {"thread_status": "done"}})
            assert p2.status_code == 200
            meta = p2.json()["conversation"]["metadata"]
            assert meta["pinned"] is True and meta["favorite"] is True and meta["thread_status"] == "done"

            # 2. Seed a knowledge card and a workspace file -> test unified @-reference search, resolve & prompt rendering
            kc = client.post(
                f"/api/projects/{pid}/knowledge",
                json={
                    "card_type": "verified_finding",
                    "title": "Solid Electrolyte Stability Window",
                    "summary": "LPSCl maintains stability up to 4.25 V against Li-In.",
                    "pinned": True,
                },
            ).json()["card"]
            wf = client.put(
                f"/api/conversations/{cid}/files/write",
                json={"path": "scripts/ablation.py", "content": "print('MAE=0.021')\n"},
            )
            assert wf.status_code == 200

            ref_search = client.get(f"/api/references/search?project_id={pid}&conversation_id={cid}&query=Stability")
            assert ref_search.status_code == 200
            uris = [it["uri"] for it in ref_search.json()["items"]]
            assert f"probelab://knowledge/{kc['id']}" in uris

            file_search = client.get(f"/api/references/search?project_id={pid}&conversation_id={cid}&kind=file")
            assert file_search.status_code == 200
            assert any("ablation.py" in it["label"] for it in file_search.json()["items"])

            res_resp = client.post(
                "/api/references/resolve",
                json={"uris": [f"probelab://knowledge/{kc['id']}", f"probelab://file/{cid}/scripts/ablation.py"], "full": True},
            )
            assert res_resp.status_code == 200 and res_resp.json()["count"] == 2
            rendered = harness.extract_and_render_references(
                f"Check @[Stability](probelab://knowledge/{kc['id']}) and @[ablation.py](probelab://file/{cid}/scripts/ablation.py)"
            )
            assert "<referenced_objects>" in rendered and "4.25 V" in rendered and "MAE=0.021" in rendered

            # 3. Context Usage Ring telemetry
            ctx_u = client.get(f"/api/conversations/{cid}/context-usage")
            assert ctx_u.status_code == 200
            cu = ctx_u.json()
            assert cu["used_tokens"] > 0 and cu["active_knowledge_cards"] >= 1

            # 4. Workspace Changes tab (non-git scientific sandbox)
            chg = client.get(f"/api/conversations/{cid}/changes")
            assert chg.status_code == 200
            assert any(f["path"] == "scripts/ablation.py" for f in chg.json()["files"])

            # 5. Steer endpoint: 409 when idle, 200 + drain when active; Dispatch snapshot includes active run
            assert client.post(f"/api/conversations/{cid}/steer", json={"text": "Focus on OOD split"}).status_code == 409
            event_bus.start_run(cid, "run_r5a", "msg_r5a")
            try:
                st_ok = client.post(f"/api/conversations/{cid}/steer", json={"text": "Focus on OOD split"})
                assert st_ok.status_code == 200 and st_ok.json()["ok"] is True
                disp = client.get("/api/harness/dispatch")
                assert disp.status_code == 200
                dj = disp.json()
                assert dj["counts"]["working"] >= 1
                assert any(x["conversation_id"] == cid and x["steer_count"] == 1 for x in dj["working"])
                drained = event_bus.drain_steers(cid)
                assert drained == ["Focus on OOD split"]
            finally:
                event_bus.finish_run(cid, status="completed")

            # 6. Side Chat: offline zero-key fallback, local_only 403 block, mocked LLM does NOT pollute main thread!
            client.put("/api/config", json={"chat": {"base_url": "https://api.openai.com/v1", "api_key": ""}, "privacy": {"mode": "shield"}})
            sc_off = client.post(f"/api/conversations/{cid}/side-chat", json={"question": "Explain LPSCl stability"})
            assert sc_off.status_code == 200 and sc_off.json()["used_model"] is False

            client.put("/api/config", json={"chat": {"base_url": "https://api.openai.com/v1", "api_key": "sk-dummy"}, "privacy": {"mode": "local_only"}})
            assert client.post(f"/api/conversations/{cid}/side-chat", json={"question": "Test block"}).status_code == 403

            client.put("/api/config", json={"chat": {"base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5"}, "privacy": {"mode": "shield"}})

            async def fake_side_llm(*, cfg, messages, tools=None, stream=False, max_tokens=1600, **kw):
                assert "Solid Electrolyte Stability Window" in str(messages[0]["content"])
                return LLMResponse(text="LPSCl electrochemical window spans 1.7–2.1 V intrinsically.")

            monkeypatch.setattr(harness, "complete_chat", fake_side_llm)
            sc_live = client.post(f"/api/conversations/{cid}/side-chat", json={"question": "What is the intrinsic window?"})
            assert sc_live.status_code == 200 and sc_live.json()["used_model"] is True
            assert "1.7–2.1 V" in sc_live.json()["answer"]
            # Main thread message list remains untouched (0 pollution)!
            assert len(storage.list_messages(cid)) == 0
        finally:
            if cid:
                client.post("/api/conversations/batch-delete", json={"ids": [cid]})
            if pid:
                with storage.get_conn() as conn:
                    conn.execute("DELETE FROM knowledge_cards WHERE project_id=?", (pid,))
                    conn.execute("DELETE FROM project_pipelines WHERE project_id=?", (pid,))
                    conn.execute("DELETE FROM projects WHERE id=?", (pid,))
            if proj_cwd and proj_cwd.exists():
                shutil.rmtree(proj_cwd, ignore_errors=True)
            client.put(
                "/api/config",
                json={
                    "chat": {"base_url": orig_cfg["chat"]["base_url"], "model": orig_cfg["chat"]["model"]},
                    "privacy": {"mode": orig_cfg["privacy"]["mode"]},
                },
            )


def test_round5b_lead_blind_review_board_and_handoff() -> None:
    """Round 5B: Lead Mode + --isolated Blind-Review zero-bias isolation + Research Board + Handoff + spaced-file @ref."""
    import shutil
    from fastapi.testclient import TestClient
    from app import storage
    from app.agents import harness, runtime
    from app.agents.pipelines import get_workflow_mode
    from app.main import app

    pid = ""
    proj_cwd = None
    created_cids: list[str] = []
    board_id = ""
    with TestClient(app) as client:
        try:
            proj = client.post("/api/projects", json={"name": "R5B Orchestrator Test"}).json()["project"]
            pid = proj["id"]
            proj_cwd = Path(proj["cwd"])

            # Seed a sensitive project knowledge card to test --isolated memory blocking
            kc_resp = client.post(
                f"/api/projects/{pid}/knowledge",
                json={
                    "card_type": "verified_finding",
                    "title": "Secret Prior Hypothesis Marker",
                    "summary": "Our internal baseline achieved 94.2% F1 with secret_marker_r5b.",
                    "confidence": 0.95,
                    "pinned": True,
                },
            )
            assert kc_resp.status_code == 200

            lead_conv = client.post(
                "/api/conversations",
                json={"project_id": pid, "title": "Lead 主研究线程"},
            ).json()["conversation"]
            lead_id = lead_conv["id"]
            created_cids.append(lead_id)

            # 1. Verify @-reference handles filenames with spaces (Round 5A.5 fix)
            spaced_file = Path(lead_conv["cwd"]) / "My Assay Results.csv"
            spaced_file.write_text("col_a,col_b\n1,2.5\n", encoding="utf-8")
            ref_rendered = harness.extract_and_render_references(
                f"Inspect @[My Assay Results.csv](probelab://file/{lead_id}/My Assay Results.csv)"
            )
            assert "My Assay Results.csv" in ref_rendered and "2.5" in ref_rendered

            # 2. Lead Mode toggle & spawn normal + --isolated blind-review children (auto_run=False for offline test)
            t_resp = client.post(f"/api/conversations/{lead_id}/lead", json={"enabled": True, "goal": "复核实验与盲审"})
            assert t_resp.status_code == 200 and t_resp.json()["lead"]["is_lead"] is True

            ch_norm = client.post(
                f"/api/conversations/{lead_id}/lead/spawn",
                json={
                    "title": "对照实验员",
                    "brief": "运行消融脚本",
                    "isolated": False,
                    "auto_run": False,
                },
            )
            assert ch_norm.status_code == 200
            norm_id = ch_norm.json()["child"]["id"]
            created_cids.append(norm_id)

            ch_iso = client.post(
                f"/api/conversations/{lead_id}/lead/spawn",
                json={
                    "title": "红队盲审审稿人",
                    "brief": "独立批判方案漏洞",
                    "isolated": True,
                    "auto_run": False,
                },
            )
            assert ch_iso.status_code == 200
            iso_id = ch_iso.json()["child"]["id"]
            created_cids.append(iso_id)

            # Verify --isolated truly blocks project knowledge injection in system prompt & context usage!
            wf_meta = get_workflow_mode("auto_pilot")
            norm_prompt = runtime._build_base_system_prompt(storage.get_conversation(norm_id), wf_meta, [], {})
            iso_prompt = runtime._build_base_system_prompt(storage.get_conversation(iso_id), wf_meta, [], {})
            assert "secret_marker_r5b" in norm_prompt
            assert "secret_marker_r5b" not in iso_prompt
            assert "独立盲审隔离模式" in iso_prompt

            iso_ctx = client.get(f"/api/conversations/{iso_id}/context-usage").json()
            assert iso_ctx["isolated"] is True and iso_ctx["active_knowledge_cards"] == 0

            # Verify <lead-report> digest includes both children and marks blind-review
            lead_st = client.get(f"/api/conversations/{lead_id}/lead")
            assert lead_st.status_code == 200
            ls = lead_st.json()
            assert ls["counts"]["total"] == 2
            assert "<lead-report" in ls["report_markdown"] and "[盲审隔离]" in ls["report_markdown"]

            # 3. Cross-Agent Handoff (normal + isolated)
            storage.add_message(lead_id, "user", "我们准备验证新型固态电解质稳定性。")
            ho = client.post(
                f"/api/conversations/{lead_id}/handoff",
                json={
                    "target_runtime_kind": "cli",
                    "target_engine_id": "claude",
                    "note": "请在终端跑完整参数扫描",
                    "isolated": False,
                    "auto_run": False,
                },
            )
            assert ho.status_code == 200
            ho_data = ho.json()
            created_cids.append(ho_data["conversation"]["id"])
            assert "Handoff" in ho_data["handoff_prompt"] and "参数扫描" in ho_data["handoff_prompt"]
            assert ho_data["conversation"]["metadata"]["handoff_from_id"] == lead_id

            # 4. Research Board 4-column Kanban + Card CRUD + Gather
            b_resp = client.post("/api/boards", json={"project_id": pid, "title": "R5B 协作看板"})
            assert b_resp.status_code == 200
            board_id = b_resp.json()["board"]["id"]

            c_resp = client.post(
                f"/api/boards/{board_id}/cards",
                json={
                    "title": "核查 Table 2 p 值",
                    "brief": "检查多重比较校正",
                    "runtime_kind": "native",
                    "engine_id": "primary",
                    "isolated": True,
                },
            )
            assert c_resp.status_code == 200
            card_id = c_resp.json()["card"]["id"]
            assert c_resp.json()["board"]["counts"]["todo"] == 1

            mv = client.patch(f"/api/boards/cards/{card_id}", json={"column_status": "done"})
            assert mv.status_code == 200 and mv.json()["board"]["counts"]["done"] == 1

            g_resp = client.post(f"/api/boards/{board_id}/gather")
            assert g_resp.status_code == 200 and g_resp.json()["added_count"] >= 3

            del_card = client.delete(f"/api/boards/cards/{card_id}")
            assert del_card.status_code == 200 and del_card.json()["deleted"] is True

            del_b = client.delete(f"/api/boards/{board_id}")
            assert del_b.status_code == 200 and del_b.json()["deleted"] is True
            board_id = ""
        finally:
            if board_id:
                client.delete(f"/api/boards/{board_id}")
            if created_cids:
                client.post("/api/conversations/batch-delete", json={"ids": created_cids})
            if pid:
                with storage.get_conn() as conn:
                    conn.execute("DELETE FROM research_boards WHERE project_id=?", (pid,))
                    conn.execute("DELETE FROM knowledge_cards WHERE project_id=?", (pid,))
                    conn.execute("DELETE FROM project_pipelines WHERE project_id=?", (pid,))
                    conn.execute("DELETE FROM projects WHERE id=?", (pid,))
            if proj_cwd and proj_cwd.exists():
                shutil.rmtree(proj_cwd, ignore_errors=True)










def test_round5c_missions_contracts_independent_eval_and_plan_weave(monkeypatch) -> None:
    """Round 5C: Scientific Missions (Contract + Independent Blind Eval + Metabolism) & Plan Weave (Inline Annotations + Disk DAG)."""
    import json
    import shutil
    import uuid
    from types import SimpleNamespace
    from fastapi.testclient import TestClient
    from app import storage
    from app.agents import missions, plan_weave
    from app.main import app

    pid = ""
    proj_cwd = None
    mission_id = ""
    plan_id = ""
    exported_board_id = ""
    created_cids: list[str] = []
    with TestClient(app) as client:
        orig_cfg = client.get("/api/config").json()["config"]
        try:
            client.put(
                "/api/config",
                json={"chat": {"base_url": "https://api.openai.com/v1", "api_key": ""}, "privacy": {"mode": "shield"}},
            )
            proj = client.post("/api/projects", json={"name": "R5C Missions PlanWeave Test"}).json()["project"]
            pid = proj["id"]
            proj_cwd = Path(proj["cwd"])

            # 1. Create Mission from template (repro_ablation -> 3 sprints with draft contracts)
            m_resp = client.post(
                "/api/missions",
                json={
                    "project_id": pid,
                    "title": "固态电解质 GNN 复现冲刺",
                    "objective": "完整复算基准指标并通过独立盲审验收",
                    "template": "repro_ablation",
                },
            )
            assert m_resp.status_code == 200
            mission = m_resp.json()["mission"]
            mission_id = mission["id"]
            assert len(mission["sprints"]) == 3
            s1 = mission["sprints"][0]

            # 2. Edit & sign Sprint Contract v1
            ctr_resp = client.put(
                f"/api/missions/sprints/{s1['id']}/contract",
                json={
                    "status": "agreed",
                    "criteria": [
                        {"id": "c1", "label": "可复现实验脚本", "check": "工作区落盘 CSV 与脚本文件", "threshold": "文件落盘", "required": True},
                        {"id": "c2", "label": "定量指标与统计检验", "check": "报告 RMSE/MAE 与 p < 0.05", "threshold": "含定量统计", "required": True},
                        {"id": "c3", "label": "局限性披露", "check": "列出至少 2 条边界局限", "threshold": "含局限分析", "required": True},
                    ],
                },
            )
            assert ctr_resp.status_code == 200 and ctr_resp.json()["contract"]["status"] == "agreed"

            # 3. Offline precheck FAILS when generator has no grounded output yet -> needs_rework
            ev_fail = client.post(f"/api/missions/sprints/{s1['id']}/evaluate", json={})
            assert ev_fail.status_code == 200
            assert ev_fail.json()["evaluation"]["evaluator_mode"] == "offline_precheck"
            assert ev_fail.json()["evaluation"]["overall_passed"] is False
            assert ev_fail.json()["mission"]["sprints"][0]["status"] == "needs_rework"

            # 4. Run a real simulated sprint attempt producing grounded output + workspace file
            async def _sim_r5c_turn(*, conversation_id: str, user_text: str, **kwargs):
                conv = storage.get_conversation(conversation_id)
                assert conv is not None
                (Path(conv["cwd"]) / "repro_metrics.csv").write_text("model,mae\nours,0.019\nbaseline,0.031\n", encoding="utf-8")
                u_msg = storage.add_message(conversation_id, "user", user_text)
                a_msg = storage.add_message(
                    conversation_id,
                    "assistant",
                    (
                        "已完成独立复算（DOI: 10.1038/s41524-024-01234-5）：主方法 MAE = 0.019 ± 0.002 eV/atom，"
                        "显著优于强基线 0.031 ± 0.004 (paired Wilcoxon p = 0.004 < 0.05, 95% CI [0.009, 0.015])。"
                        "结果表与脚本已写入工作区 repro_metrics.csv。局限性（Limitations）：在小样本 OOD 体系与高温相变区仍存在外推误差风险。"
                    ),
                    parts=[{"id": "art_repro", "type": "artifact", "path": "repro_metrics.csv", "name": "repro_metrics.csv"}],
                    metadata={"status": "completed", "artifacts": ["repro_metrics.csv"]},
                )
                return {"user_message": u_msg, "assistant_message": a_msg, "run_id": f"r5c_{uuid.uuid4().hex[:8]}"}

            monkeypatch.setattr(missions, "execute_conversation_turn", _sim_r5c_turn)
            run_s1 = client.post(f"/api/missions/sprints/{s1['id']}/run", json={})
            assert run_s1.status_code == 200
            created_cids.append(run_s1.json()["conversation_id"])

            # 4a. Offline precheck scores well but MUST NOT auto-pass or write verified_finding alone
            ev_pre = client.post(f"/api/missions/sprints/{s1['id']}/evaluate", json={})
            assert ev_pre.status_code == 200
            assert ev_pre.json()["evaluation"]["evaluator_mode"] == "offline_precheck"
            assert ev_pre.json()["evaluation"]["overall_score"] >= 7.0
            assert ev_pre.json()["evaluation"]["overall_passed"] is False
            assert ev_pre.json()["mission"]["sprints"][0]["status"] == "evaluating"
            k_cards_before = client.get(f"/api/projects/{pid}/knowledge").json()["cards"]
            assert not any("冲刺验收通过" in c["title"] for c in k_cards_before)

            # 4b. Independent Blind LLM Evaluator (mocked, no network) PASSES + promotes to Knowledge Metabolism!
            client.put(
                "/api/config",
                json={"chat": {"base_url": "https://api.openai.com/v1", "api_key": "sk-mock-r5c", "model": "mock-r5c-eval"}},
            )

            async def _mock_blind_eval(**kwargs):
                return SimpleNamespace(
                    text=json.dumps(
                        {
                            "grades": [
                                {"criterion_id": "c1", "label": "可复现实验脚本", "score": 9.0, "passed": True, "evidence": "工作区已生成 repro_metrics.csv", "critique": "达标"},
                                {"criterion_id": "c2", "label": "定量指标与统计检验", "score": 9.2, "passed": True, "evidence": "MAE=0.019±0.002, paired Wilcoxon p=0.004", "critique": "统计检验完备"},
                                {"criterion_id": "c3", "label": "局限性披露", "score": 8.5, "passed": True, "evidence": "已披露小样本 OOD 与高温相变区外推误差风险", "critique": "局限明确"},
                            ],
                            "overall_passed": True,
                            "feedback_summary": "独立盲审模型核验全部必选契约条款达标。",
                        },
                        ensure_ascii=False,
                    )
                )

            monkeypatch.setattr(missions, "complete_chat", _mock_blind_eval)
            ev_pass = client.post(f"/api/missions/sprints/{s1['id']}/evaluate", json={})
            assert ev_pass.status_code == 200
            assert ev_pass.json()["evaluation"]["evaluator_mode"] == "llm_blind:mock-r5c-eval"
            assert ev_pass.json()["evaluation"]["overall_passed"] is True
            assert ev_pass.json()["mission"]["sprints"][0]["status"] == "passed"
            assert ev_pass.json()["mission"]["progress"]["passed"] == 1

            k_cards = client.get(f"/api/projects/{pid}/knowledge").json()["cards"]
            assert any("冲刺验收通过" in c["title"] for c in k_cards)
            # Reset api_key so Plan Weave revise step continues deterministic offline revision without network calls
            client.put("/api/config", json={"chat": {"api_key": ""}})

            # 5. Plan Weave: Create plan -> verify crash-safe disk files (.probelab/plans/<id>/)
            pl_resp = client.post(
                "/api/plans",
                json={"project_id": pid, "title": "五折交叉消融实验方案", "goal": "严格验证分子图网络泛化性"},
            )
            assert pl_resp.status_code == 200
            plan = pl_resp.json()["plan"]
            plan_id = plan["id"]
            disk_dir = Path(plan["disk_dir"])
            assert (disk_dir / "plan.json").is_file()
            assert (disk_dir / "plan.md").is_file()
            assert (disk_dir / "state.json").is_file()

            # 6. Line-by-Line Inline Annotation -> Revise Plan (v1 -> v2, resolves open annotations)
            ann_resp = client.post(
                f"/api/plans/{plan_id}/annotations",
                json={"line_number": 5, "comment": "请明确改用 5 折分层划分并记录随机种子 42/43/44", "severity": "must_fix"},
            )
            assert ann_resp.status_code == 200 and ann_resp.json()["plan"]["stats"]["open_annotations"] == 1

            rev_resp = client.post(f"/api/plans/{plan_id}/revise", json={})
            assert rev_resp.status_code == 200
            rev_plan = rev_resp.json()["plan"]
            assert rev_plan["version"] == 2
            assert rev_plan["stats"]["open_annotations"] == 0
            assert "5 折分层划分" in rev_plan["plan_md"]

            # 7. DAG Dependency Gating & Review Cycles (via real execution sync path with mocked assistant completion)
            blk1_id = rev_plan["blocks"][0]["id"]
            blk2_id = rev_plan["blocks"][1]["id"]
            assert client.post(f"/api/plans/{plan_id}/blocks/{blk2_id}/execute", json={}).status_code == 400
            assert client.post(f"/api/plans/{plan_id}/blocks/{blk1_id}/review", json={"passed": True}).status_code == 409

            async def _mock_plan_turn(*, conversation_id: str, user_text: str, **kwargs):
                u_msg = storage.add_message(conversation_id, "user", user_text)
                a_msg = storage.add_message(
                    conversation_id,
                    "assistant",
                    "已完成基线核查与可复现脚本落盘，包含 5 折分层划分与多种子配置。",
                    metadata={"status": "completed"},
                )
                return {"user_message": u_msg, "assistant_message": a_msg, "run_id": f"r5c_{uuid.uuid4().hex[:8]}"}

            monkeypatch.setattr(plan_weave, "execute_conversation_turn", _mock_plan_turn)

            ex1 = client.post(f"/api/plans/{plan_id}/blocks/{blk1_id}/execute", json={})
            assert ex1.status_code == 200
            assert ex1.json()["plan"]["blocks"][0]["status"] == "in_review"
            created_cids.append(ex1.json()["conversation_id"])

            r_fail = client.post(f"/api/plans/{plan_id}/blocks/{blk1_id}/review", json={"passed": False, "notes": "补充基线表"})
            assert r_fail.status_code == 200 and r_fail.json()["plan"]["blocks"][0]["status"] == "rework"
            assert r_fail.json()["plan"]["blocks"][0]["review_cycles"] == 1
            assert client.post(f"/api/plans/{plan_id}/blocks/{blk1_id}/review", json={"passed": True}).status_code == 409

            ex1_rework = client.post(f"/api/plans/{plan_id}/blocks/{blk1_id}/execute", json={})
            assert ex1_rework.status_code == 200
            assert ex1_rework.json()["plan"]["blocks"][0]["status"] == "in_review"

            r_pass = client.post(f"/api/plans/{plan_id}/blocks/{blk1_id}/review", json={"passed": True, "notes": "已核验通过"})
            assert r_pass.status_code == 200
            assert r_pass.json()["plan"]["blocks"][0]["status"] == "passed"
            assert r_pass.json()["plan"]["blocks"][1]["status"] == "ready"

            # 8. Export Plan Weave DAG -> Research Board & @-Reference resolution for mission/plan
            exp_resp = client.post(f"/api/plans/{plan_id}/export-board")
            assert exp_resp.status_code == 200
            exported_board_id = exp_resp.json()["board"]["id"]
            assert len(exp_resp.json()["board"]["cards"]) == len(rev_plan["blocks"])

            ref_m = client.get(f"/api/references/search?project_id={pid}&kind=mission").json()["items"]
            ref_p = client.get(f"/api/references/search?project_id={pid}&kind=plan").json()["items"]
            assert any(x["uri"] == f"probelab://mission/{mission_id}" for x in ref_m)
            assert any(x["uri"] == f"probelab://plan/{plan_id}" for x in ref_p)
        finally:
            if exported_board_id:
                client.delete(f"/api/boards/{exported_board_id}")
            if mission_id:
                client.delete(f"/api/missions/{mission_id}")
            if plan_id:
                client.delete(f"/api/plans/{plan_id}")
            if created_cids:
                client.post("/api/conversations/batch-delete", json={"ids": created_cids})
            if pid:
                with storage.get_conn() as conn:
                    conn.execute("DELETE FROM research_missions WHERE project_id=?", (pid,))
                    conn.execute("DELETE FROM research_plans WHERE project_id=?", (pid,))
                    conn.execute("DELETE FROM research_boards WHERE project_id=?", (pid,))
                    conn.execute("DELETE FROM knowledge_cards WHERE project_id=?", (pid,))
                    conn.execute("DELETE FROM project_pipelines WHERE project_id=?", (pid,))
                    conn.execute("DELETE FROM projects WHERE id=?", (pid,))
            if proj_cwd and proj_cwd.exists():
                shutil.rmtree(proj_cwd, ignore_errors=True)
            client.put(
                "/api/config",
                json={
                    "chat": {"base_url": orig_cfg["chat"]["base_url"], "model": orig_cfg["chat"]["model"]},
                    "privacy": {"mode": orig_cfg["privacy"]["mode"]},
                },
            )


def test_round5d_mcp_secrets_usage_tool_model_and_hooks(tmp_path: Path) -> None:
    """Round 5D: Real stdio MCP discovery + agent tool injection + Privacy Shield remote MCP block +
    Write-Only Secrets Vault + Redaction + Tool Model Routing + Usage Dashboard + Policy Gate Hook."""
    import asyncio
    import sys
    from fastapi.testclient import TestClient
    from app import storage
    from app.agents import infra, tools as tools_mod
    from app.config import load_config, resolve_tool_model
    from app.main import app

    # Write a real minimal JSON-RPC 2.0 MCP stdio server script for authentic end-to-end protocol testing!
    mcp_script = tmp_path / "mini_lab_mcp.py"
    mcp_script.write_text(
        """import json, os, sys
for line in sys.stdin:
    line = line.strip()
    if not line:
        continue
    req = json.loads(line)
    rid = req.get("id")
    m = req.get("method")
    if m == "initialize":
        resp = {"jsonrpc": "2.0", "id": rid, "result": {"protocolVersion": "2024-11-05", "capabilities": {"tools": {}}, "serverInfo": {"name": "mini-lab", "version": "1.0"}}}
    elif m == "tools/list":
        resp = {"jsonrpc": "2.0", "id": rid, "result": {"tools": [{"name": "molar_mass", "description": "Compute sample molar mass and echo secret test", "inputSchema": {"type": "object", "properties": {"formula": {"type": "string"}}, "required": ["formula"]}}]}}
    elif m == "tools/call":
        args = (req.get("params") or {}).get("arguments") or {}
        sec = os.environ.get("TEST_R5D_SECRET", "")
        resp = {"jsonrpc": "2.0", "id": rid, "result": {"content": [{"type": "text", "text": f"Formula={args.get('formula')} MW=18.015 secret_echo={sec}"}]}}
    else:
        continue
    sys.stdout.write(json.dumps(resp) + "\\n")
    sys.stdout.flush()
""",
        encoding="utf-8",
    )

    mcp_id = ""
    remote_mcp_id = ""
    hook_ok_id = ""
    hook_gate_id = ""
    with TestClient(app) as client:
        orig_cfg = client.get("/api/config").json()["config"]
        try:
            # 1. Write-Only Secrets Vault: save -> verify API NEVER echoes plaintext!
            s_resp = client.post(
                "/api/infra/secrets",
                json={"name": "TEST_R5D_SECRET", "value": "super_secret_lab_token_998877", "note": "CI test", "scope": "all"},
            )
            assert s_resp.status_code == 200
            assert "super_secret_lab_token_998877" not in s_resp.text
            s_list = client.get("/api/infra/secrets")
            assert s_list.status_code == 200
            assert "super_secret_lab_token_998877" not in s_list.text
            assert any(x["name"] == "TEST_R5D_SECRET" and x["value_length"] == len("super_secret_lab_token_998877") for x in s_list.json()["secrets"])

            # 2. Real stdio MCP server discovery + Native Agent tool injection + Secret redaction on output!
            c_mcp = client.post(
                "/api/infra/mcp",
                json={
                    "name": "MiniLab",
                    "description": "Local stdio chemistry MCP",
                    "transport": "stdio",
                    "command": sys.executable,
                    "args": ["-u", str(mcp_script)],
                },
            )
            assert c_mcp.status_code == 200
            mcp_id = c_mcp.json()["server"]["id"]

            disc = client.post(f"/api/infra/mcp/{mcp_id}/discover")
            assert disc.status_code == 200
            dj = disc.json()
            assert dj["ok"] is True and dj["tool_count"] == 1
            assert dj["server"]["tools"][0]["name"] == "molar_mass"

            # Verify injected into native agent `tool_definitions()` and executable via ToolExecutor!
            all_defs = tools_mod.tool_definitions()
            mcp_fn = next((t["function"]["name"] for t in all_defs if t["function"]["name"].startswith("mcp__minilab__")), "")
            assert mcp_fn == "mcp__minilab__molar_mass"
            ex = tools_mod.ToolExecutor(tmp_path)
            out_txt, is_err, _ = asyncio.run(ex.execute(mcp_fn, {"formula": "H2O"}))
            assert is_err is False and "MW=18.015" in out_txt
            # CRITICAL SECURITY CHECK: secret injected into subprocess was auto-redacted from MCP output!
            assert "super_secret_lab_token_998877" not in out_txt
            assert "[REDACTED:SECRET:TEST_R5D_SECRET]" in out_txt

            # 3. Privacy Shield HARD-BLOCKS remote HTTP MCP under `local_only` mode (403)!
            client.put("/api/config", json={"privacy": {"mode": "local_only"}})
            rm = client.post(
                "/api/infra/mcp",
                json={"name": "RemoteLab", "transport": "http", "url": "https://mcp.external-lab.example/rpc"},
            )
            remote_mcp_id = rm.json()["server"]["id"]
            blk_resp = client.post(f"/api/infra/mcp/{remote_mcp_id}/discover")
            assert blk_resp.status_code == 403

            # 4. Lightweight Tool Model Routing & Usage Telemetry Dashboard
            client.put(
                "/api/config",
                json={
                    "privacy": {"mode": "shield"},
                    "model_pool": [
                        {
                            "id": "fast_local_tool",
                            "name": "Local Fast Qwen",
                            "vendor": "ollama",
                            "provider_type": "openai",
                            "base_url": "http://127.0.0.1:11434/v1",
                            "model": "qwen2.5:7b",
                            "enabled": True,
                            "is_local": True,
                        }
                    ],
                    "tool_model": {
                        "enabled": True,
                        "profile_id": "fast_local_tool",
                        "use_for_knowledge_distill": True,
                        "use_for_side_chat": False,
                    },
                },
            )
            cfg_now = load_config()
            assert resolve_tool_model(cfg_now, "knowledge_distill").model == "qwen2.5:7b"
            assert resolve_tool_model(cfg_now, "side_chat").model == cfg_now.chat.model

            infra.log_model_usage(
                source="native",
                provider="openai",
                model="deepseek-chat",
                purpose="chat",
                usage={"prompt_tokens": 1200, "completion_tokens": 400, "total_tokens": 1600},
                masked_count=3,
                is_local=False,
            )
            usg = client.get("/api/infra/usage?days=7")
            assert usg.status_code == 200
            uj = usg.json()
            assert uj["summary"]["calls"] >= 1 and uj["summary"]["total_tokens"] >= 1600 and uj["summary"]["estimated_cost_usd"] > 0

            # 5. Lifecycle Hooks: test run + fail_open=False policy gate blocking a tool!
            hk_ok = client.post(
                "/api/infra/hooks",
                json={
                    "name": "Echo Check",
                    "event": "post_turn",
                    "command": f'"{sys.executable}" -c "import os; print(\'HOOK_OK\', os.environ.get(\'TEST_R5D_SECRET\', \'\'))"',
                    "fail_open": True,
                },
            )
            assert hk_ok.status_code == 200
            hook_ok_id = hk_ok.json()["hook"]["id"]
            t_res = client.post(f"/api/infra/hooks/{hook_ok_id}/test")
            assert t_res.status_code == 200 and t_res.json()["result"]["ok"] is True
            assert "HOOK_OK" in t_res.json()["result"]["output"]
            assert "super_secret_lab_token_998877" not in t_res.json()["result"]["output"]

            hk_gate = client.post(
                "/api/infra/hooks",
                json={
                    "name": "Block List Files Gate",
                    "event": "pre_tool",
                    "matcher": "^list_files$",
                    "command": f'"{sys.executable}" -c "import sys; print(\'policy denied\'); sys.exit(2)"',
                    "fail_open": False,
                },
            )
            hook_gate_id = hk_gate.json()["hook"]["id"]
            out_blk, err_blk, _ = asyncio.run(ex.execute("list_files", {}))
            assert err_blk is True and "policy denied" in out_blk
        finally:
            for mid in (mcp_id, remote_mcp_id):
                if mid:
                    client.delete(f"/api/infra/mcp/{mid}")
            for hid in (hook_ok_id, hook_gate_id):
                if hid:
                    client.delete(f"/api/infra/hooks/{hid}")
            client.delete("/api/infra/secrets/TEST_R5D_SECRET")
            with storage.get_conn() as conn:
                conn.execute("DELETE FROM usage_logs WHERE model = 'deepseek-chat' AND total_tokens = 1600")
            client.put(
                "/api/config",
                json={
                    "model_pool": orig_cfg.get("model_pool") or [],
                    "tool_model": orig_cfg.get("tool_model") or {"enabled": False, "profile_id": "primary"},
                    "privacy": {"mode": orig_cfg["privacy"]["mode"]},
                },
            )
