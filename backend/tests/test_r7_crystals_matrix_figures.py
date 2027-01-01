"""Round 7 Track 7A unit & integration tests (offline, isolated temp PROBELAB_DATA_DIR).

Covers:
- Research Crystals CRUD, strict epistemic lifecycle, recall filtering, superseding,
  knowledge_cards bridging (zero source mutation, real bibtex_key only), @-references,
  context usage estimation, project_hub injection, and agent tools.
- Multi-paper literature comparison matrix presets, cell-level human edits preserving
  original_value & provenance, incremental paper appending, CSV/Markdown/LaTeX booktabs export.
- pub_figure mixed CJK + Unicode superscript/subscript (\\u207b, \\u2082) 300 DPI PNG rendering,
  SVG font-family upgrade, show_title switch, and strict HTTP 400 validation.
- stats_booktabs for statistical tests, scientific model fits, and Track 7D direct table specs.
- Modular router registration and /api/meta capabilities alignment.
"""
from __future__ import annotations

import asyncio
import io
import json
import os
import sys
import tempfile
from pathlib import Path
from typing import Any

import numpy as np
import pytest
from fastapi.testclient import TestClient
from PIL import Image

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import config as app_config  # noqa: E402
from app import crystals as crystals_mod  # noqa: E402
from app import main as app_main  # noqa: E402
from app import storage  # noqa: E402
from app.agents import harness, lit_library, matrix_engine, project_hub, pub_figure, stats_engine, tools  # noqa: E402


@pytest.fixture()
def isolated_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Configure an isolated temporary PROBELAB_DATA_DIR & SQLite DB per test."""
    data_dir = tmp_path / "probelab_data"
    ws_dir = data_dir / "workspaces"
    data_dir.mkdir(parents=True, exist_ok=True)
    ws_dir.mkdir(parents=True, exist_ok=True)
    monkeypatch.setenv("PROBELAB_DATA_DIR", str(data_dir))
    monkeypatch.setattr(app_config, "RUNTIME_DIR", data_dir)
    monkeypatch.setattr(app_config, "WORKSPACES_DIR", ws_dir)
    monkeypatch.setattr(storage, "RUNTIME_DIR", data_dir)
    monkeypatch.setattr(storage, "DB_PATH", data_dir / "deeplab.sqlite3")
    monkeypatch.setattr(storage, "WORKSPACES_DIR", ws_dir)
    storage.init_db()
    client = TestClient(app_main.app)
    return {"client": client, "data_dir": data_dir, "tmp_path": tmp_path}


def _create_seeded_project(tmp_path: Path, name: str = "R7 Test Project") -> dict[str, Any]:
    cwd = tmp_path / f"ws_{name.replace(' ', '_').lower()}"
    cwd.mkdir(parents=True, exist_ok=True)
    return storage.create_project(name=name, cwd=str(cwd), description="Round 7 test project")


def _seed_matrix(project_id: str, paper_id: str, title: str = "CO2RR Catalyst Paper") -> dict[str, Any]:
    cols = list(lit_library.DEFAULT_MATRIX_COLUMNS)
    rows = [
        {
            "paper_id": paper_id,
            "title": title,
            "year": 2026,
            "doi": "10.1000/test.2026.01",
            "fulltext_status": "parsed",
            "cells": {
                cols[0]: {
                    "value": "Cu-N-C single-atom catalyst & 95% selectivity",
                    "exact_quote": "Cu-N-C achieved 95% selectivity toward CO.",
                    "page_number": 3,
                    "quote_verified": True,
                    "verified": True,
                    "match_score": 0.96,
                    "source_scope": "fulltext",
                },
                cols[1]: {
                    "value": "CO2 reduction at -0.8 V vs RHE",
                    "exact_quote": "Evaluated at -0.8 V vs RHE in 0.1 M KHCO3.",
                    "page_number": 4,
                    "quote_verified": False,
                    "verified": False,
                    "match_score": 0.42,
                    "source_scope": "unverified",
                },
                cols[2]: {
                    "value": "Operando XAS_analysis #1",
                    "exact_quote": "",
                    "page_number": None,
                    "quote_verified": False,
                    "verified": False,
                    "match_score": 0.0,
                    "source_scope": "unverified",
                },
                cols[3]: {
                    "value": "Stable for 100 h",
                    "exact_quote": "No decay over 100 h.",
                    "page_number": 6,
                    "quote_verified": True,
                    "verified": True,
                    "match_score": 0.95,
                    "source_scope": "fulltext",
                },
                cols[4]: {
                    "value": "Mass transport limited at high current",
                    "exact_quote": "Limited above 200 mA cm-2.",
                    "page_number": 7,
                    "quote_verified": True,
                    "verified": False,
                    "match_score": 0.91,
                    "source_scope": "fulltext",
                },
            },
        }
    ]
    return storage.save_literature_matrix(
        project_id=project_id,
        title="CO2RR 对比矩阵_100%测试 & 验证",
        columns=cols,
        rows=rows,
        verification_summary={"total": 5, "verified": 3, "unverified": 2},
        extraction_mode="rcs_verified",
    )


# --------------------------------------------------------------------------- #
# 1. Meta capabilities & modular router paths                                  #
# --------------------------------------------------------------------------- #

def test_01_meta_capabilities_and_router_mount(isolated_env) -> None:
    client = isolated_env["client"]
    resp = client.get("/api/meta")
    assert resp.status_code == 200
    caps = resp.json().get("capabilities") or {}
    for key in (
        "research_crystals",
        "matrix_export",
        "matrix_presets",
        "auditable_matrix",
        "stats_booktabs",
    ):
        assert caps.get(key) is True, f"Missing capability {key}"

    def _collect_paths(routes) -> set[str]:
        found: set[str] = set()
        for route in routes:
            path = getattr(route, "path", None)
            if path:
                found.add(path)
            inner = getattr(route, "routes", None)
            if inner:
                found.update(_collect_paths(inner))
            original = getattr(route, "original_router", None)
            if original is not None and getattr(original, "routes", None):
                found.update(_collect_paths(original.routes))
        return found

    paths = _collect_paths(app_main.app.routes)
    for required in (
        "/api/crystals",
        "/api/crystals/recall",
        "/api/crystals/{crystal_id}",
        "/api/crystals/from-knowledge/{card_id}",
        "/api/library/matrix-presets",
        "/api/projects/{project_id}/library/matrices/{matrix_id}/cells",
        "/api/projects/{project_id}/library/matrices/{matrix_id}/append-papers",
        "/api/projects/{project_id}/library/matrices/{matrix_id}/export",
        "/api/stats/run",
        "/api/stats/fit",
        "/api/stats/booktabs",
        "/api/figures/render",
        "/api/figures/export-png",
        "/api/figures/save-to-paper",
    ):
        assert required in paths, f"Route missing: {required}"


# --------------------------------------------------------------------------- #
# 2. Research Crystals CRUD, lifecycle, recall & bridging                      #
# --------------------------------------------------------------------------- #

def test_02_crystals_crud_and_origin_type_alias(isolated_env) -> None:
    client = isolated_env["client"]
    proj = _create_seeded_project(isolated_env["tmp_path"])

    r_create = client.post(
        "/api/crystals",
        json={
            "project_id": proj["id"],
            "scope": "project",
            "crystal_type": "literature_note",
            "status": "verified",
            "source_kind": "literature_quote",
            "title": "Cu-N-C 选择性文献摘录",
            "content": "文献报道在 -0.8 V vs RHE 下 CO 法拉第效率达 95%。",
            "evidence_quote": "FE_CO reached 95% at -0.8 V vs RHE.",
            "citation_key": "zhang2026cu",
            "tags": ["CO2RR", "selectivity"],
            "pinned": True,
            "auto_recall": True,
        },
    )
    assert r_create.status_code == 200
    c = r_create.json()["crystal"]
    assert c["origin_type"] == "literature"
    assert c["source_origin_label"] == "文献摘录"
    assert c["citation_key"] == "zhang2026cu"
    assert c["pinned"] is True

    # Internal crystal
    r_int = client.post(
        "/api/crystals",
        json={
            "project_id": proj["id"],
            "crystal_type": "formula",
            "status": "candidate",
            "source_kind": "statistical_result",
            "title": "Arrhenius 表观活化能换算式",
            "content": "Ea = -slope * R (kJ/mol)",
        },
    )
    assert r_int.status_code == 200
    c_int = r_int.json()["crystal"]
    assert c_int["origin_type"] == "internal"
    assert c_int["source_origin_label"] == "内部结晶"
    assert c_int["status"] == "candidate"

    # List & filter
    r_list = client.get(f"/api/crystals?project_id={proj['id']}&status=verified")
    assert r_list.status_code == 200
    body = r_list.json()
    assert len(body["crystals"]) == 1
    assert body["counts"]["verified"] == 1

    # Patch candidate -> verified
    r_patch = client.patch(f"/api/crystals/{c_int['id']}", json={"status": "verified", "tags": ["kinetics"]})
    assert r_patch.status_code == 200
    assert r_patch.json()["crystal"]["status"] == "verified"

    # Delete
    r_del = client.delete(f"/api/crystals/{c_int['id']}")
    assert r_del.status_code == 200
    assert r_del.json()["deleted"] is True


def test_03_crystals_validation_rejects_bad_inputs(isolated_env) -> None:
    client = isolated_env["client"]
    assert client.post("/api/crystals", json={"title": "   "}).status_code == 400
    assert client.post("/api/crystals", json={"title": "x", "scope": "invalid"}).status_code == 400
    assert client.post("/api/crystals", json={"title": "x", "crystal_type": "bogus"}).status_code == 400
    assert client.post("/api/crystals", json={"title": "x", "status": "approved"}).status_code == 400
    assert client.post("/api/crystals", json={"title": "x", "source_kind": "rumor"}).status_code == 400

    ok = client.post("/api/crystals", json={"title": "Valid"}).json()["crystal"]
    assert client.patch(f"/api/crystals/{ok['id']}", json={"supersedes_id": ok["id"]}).status_code == 400
    assert client.delete("/api/crystals/nonexistent").status_code == 404


def test_04_crystals_track7d_library_matrix_compat(isolated_env) -> None:
    """Track 7D createCrystalFromPayload sends source_kind='library_matrix' and source_quote."""
    client = isolated_env["client"]
    resp = client.post(
        "/api/crystals",
        json={
            "project_id": "default",
            "title": "矩阵单元格沉淀",
            "content": "催化剂稳定性达到 100 h",
            "origin_type": "literature",
            "source_kind": "library_matrix",
            "source_quote": "No decay over 100 h.",
            "page_number": 6,
            "paper_id": "pap_123",
            "doi": "10.1000/abc",
            "citation_key": "li2026stable",
            "status": "verified",
        },
    )
    assert resp.status_code == 200
    cry = resp.json()["crystal"]
    assert cry["source_kind"] == "literature_quote"
    assert cry["origin_type"] == "literature"
    assert cry["evidence_quote"] == "No decay over 100 h."
    assert cry["source_uri"] == "probelab://library/pap_123#page=6"
    assert cry["source_label"] == "DOI: 10.1000/abc"


def test_05_crystals_recall_only_verified_auto_recall_and_ranking(isolated_env) -> None:
    client = isolated_env["client"]
    proj = _create_seeded_project(isolated_env["tmp_path"], "Recall Proj")
    pid = proj["id"]

    c_cand = crystals_mod.create_crystal(
        project_id=pid, status="candidate", title="候选催化剂结论", content="catalyst activity", auto_recall=True
    )
    c_off = crystals_mod.create_crystal(
        project_id=pid, status="verified", title="关闭自动召回", content="catalyst activity", auto_recall=False
    )
    c_sup = crystals_mod.create_crystal(
        project_id=pid, status="superseded", title="旧版催化剂", content="catalyst activity", auto_recall=True
    )
    c_ver = crystals_mod.create_crystal(
        project_id=pid, status="verified", title="已核验常规结晶", content="catalyst selectivity", pinned=False, auto_recall=True
    )
    c_pin = crystals_mod.create_crystal(
        project_id=pid, status="verified", title="置顶核心公式", content="general baseline", pinned=True, auto_recall=True
    )
    c_glob = crystals_mod.create_crystal(
        project_id="other_proj", scope="global", status="verified", title="全局结晶", content="catalyst protocol", auto_recall=True
    )

    resp = client.get(f"/api/crystals/recall?project_id={pid}&q=catalyst&limit=8")
    assert resp.status_code == 200
    ids = [x["id"] for x in resp.json()["crystals"]]
    assert c_cand["id"] not in ids
    assert c_off["id"] not in ids
    assert c_sup["id"] not in ids
    assert c_pin["id"] == ids[0]  # pinned first
    assert c_ver["id"] in ids
    assert c_glob["id"] in ids

    # usage_count increments when requested
    crystals_mod.recall_crystals(pid, q="catalyst", limit=8, increment_usage=True)
    assert crystals_mod.get_crystal(c_ver["id"])["usage_count"] == 1


def test_06_crystals_supersede_lifecycle(isolated_env) -> None:
    proj = _create_seeded_project(isolated_env["tmp_path"], "Supersede Proj")
    old = crystals_mod.create_crystal(
        project_id=proj["id"], status="verified", title="旧阈值 0.5", content="old threshold", pinned=True
    )
    new = crystals_mod.create_crystal(
        project_id=proj["id"],
        status="verified",
        title="新阈值 0.72",
        content="updated threshold",
        supersedes_id=old["id"],
        pinned=True,
    )
    old_after = crystals_mod.get_crystal(old["id"])
    assert old_after["status"] == "superseded"
    assert old_after["pinned"] is False
    assert new["supersedes_id"] == old["id"]

    recalled_ids = [c["id"] for c in crystals_mod.recall_crystals(proj["id"], limit=10)]
    assert new["id"] in recalled_ids
    assert old["id"] not in recalled_ids


def test_07_crystals_bridge_from_knowledge_cards_no_fabricated_cite(isolated_env) -> None:
    client = isolated_env["client"]
    proj = _create_seeded_project(isolated_env["tmp_path"], "Bridge Proj")
    pid = proj["id"]

    # Real library paper with bibtex_key
    storage.upsert_project_paper(
        pid,
        {
            "title": "Real Paper",
            "doi": "https://doi.org/10.1038/s41586-026-0001-x",
            "bibtex_key": "wang2026nature",
            "year": 2026,
        },
    )

    confirmed_card, _ = storage.upsert_knowledge_card(
        project_id=pid,
        card_type="literature_evidence",
        title="已核实文献卡",
        summary="真实 DOE 数据支撑。",
        evidence="Exact quote from page 2.",
        doi_or_ref="10.1038/s41586-026-0001-x",
        source_type="library_paper",
        status="active",
        verification_source="human_confirmed",
        pinned=True,
    )
    unconfirmed_card, _ = storage.upsert_knowledge_card(
        project_id=pid,
        card_type="verified_finding",
        title="未核实候选卡",
        summary="模型提取的暂定结论。",
        doi_or_ref="10.9999/not-in-library",
        source_type="conversation",
        status="candidate",
    )

    r1 = client.post(f"/api/crystals/from-knowledge/{confirmed_card['id']}", json={"scope": "project"})
    assert r1.status_code == 200
    cry1 = r1.json()["crystal"]
    assert cry1["status"] == "verified"
    assert cry1["source_kind"] == "literature_quote"
    assert cry1["citation_key"] == "wang2026nature"
    assert cry1["source_uri"] == f"probelab://knowledge/{confirmed_card['id']}"

    r2 = client.post(f"/api/crystals/from-knowledge/{unconfirmed_card['id']}", json={})
    assert r2.status_code == 200
    cry2 = r2.json()["crystal"]
    assert cry2["status"] == "candidate"
    assert cry2["citation_key"] == ""  # Never fabricate BibTeX key!

    # Original knowledge cards remain completely untouched
    assert storage.get_knowledge_card(confirmed_card["id"])["status"] == "active"
    assert storage.get_knowledge_card(unconfirmed_card["id"])["status"] == "candidate"


def test_08_harness_references_and_context_usage_isolation(isolated_env) -> None:
    proj = _create_seeded_project(isolated_env["tmp_path"], "Harness Proj")
    pid = proj["id"]
    ver = crystals_mod.create_crystal(
        project_id=pid,
        status="verified",
        source_kind="literature_quote",
        title="XAS 配位数验证",
        content="Cu-N4 配位结构在反应前后保持稳定。",
        evidence_quote="CN = 3.9 +/- 0.2",
        citation_key="chen2026xas",
    )
    cand = crystals_mod.create_crystal(
        project_id=pid,
        status="candidate",
        title="未核验假设结晶",
        content="待实验核实",
    )

    refs = harness.search_references(query="XAS", project_id=pid, kind="crystal")
    uris = [r["uri"] for r in refs]
    assert f"probelab://crystal/{ver['id']}" in uris
    assert f"probelab://crystal/{cand['id']}" not in uris
    assert refs[0]["badge"] == "文献摘录"
    assert refs[0]["origin_type"] == "literature"

    resolved = harness.resolve_reference(f"probelab://crystal/{ver['id']}", full=True)
    assert resolved is not None
    assert "CN = 3.9 +/- 0.2" in resolved["content"]
    assert resolved["citation_key"] == "chen2026xas"

    resolved_cand = harness.resolve_reference(f"probelab://crystal/{cand['id']}")
    assert resolved_cand is not None
    assert "待核验候选" in resolved_cand["content"]

    conv = storage.create_conversation(title="Normal Conv", project_id=pid)
    usage = harness.compute_context_usage(conv["id"])
    assert usage["active_crystals"] == 1
    assert usage["estimation_method"] == "heuristic_chars_with_crystals"

    iso_conv = storage.create_conversation(title="Blind Review", project_id=pid)
    storage.update_conversation(iso_conv["id"], metadata={"isolated": True})
    iso_usage = harness.compute_context_usage(iso_conv["id"])
    assert iso_usage["active_crystals"] == 0


def test_09_project_hub_injects_only_verified_crystals(isolated_env) -> None:
    proj = _create_seeded_project(isolated_env["tmp_path"], "Hub Proj")
    pid = proj["id"]
    crystals_mod.create_crystal(
        project_id=pid, status="verified", pinned=True, auto_recall=True, title="已核验结论Alpha", content="FE 95%"
    )
    crystals_mod.create_crystal(
        project_id=pid, status="candidate", pinned=True, auto_recall=True, title="未核验泄漏Beta", content="DO NOT INJECT"
    )
    ctx = project_hub.build_knowledge_context(pid, target="chat", max_chars=2400)
    assert "【已核验科研结晶】" in ctx
    assert "已核验结论Alpha" in ctx
    assert "未核验泄漏Beta" not in ctx
    assert "DO NOT INJECT" not in ctx


def test_10_agent_tools_crystals_candidate_only_write(isolated_env) -> None:
    proj = _create_seeded_project(isolated_env["tmp_path"], "Tool Proj")
    pid = proj["id"]
    crystals_mod.create_crystal(
        project_id=pid, status="verified", auto_recall=True, title="可检索结晶", content="selectivity 92%"
    )
    executor = tools.ToolExecutor(workspace_root=proj["cwd"], project_id=pid)

    raw_save, save_err, _ = asyncio.run(
        executor.execute(
            "save_research_crystal",
            {
                "title": "AI 提议的新结晶",
                "content": "AI 发现的新趋势，需人工核验",
                "status": "verified",  # must be ignored and forced to candidate
                "crystal_type": "insight",
            },
        )
    )
    assert save_err is False
    save_data = json.loads(raw_save)
    assert save_data["ok"] is True
    assert save_data["crystal"]["status"] == "candidate"
    assert save_data["review_required"] is True

    raw_search, search_err, _ = asyncio.run(executor.execute("search_research_crystals", {"query": "selectivity"}))
    assert search_err is False
    search_data = json.loads(raw_search)
    titles = [c["title"] for c in search_data["crystals"]]
    assert "可检索结晶" in titles
    assert "AI 提议的新结晶" not in titles


# --------------------------------------------------------------------------- #
# 3. Literature Comparison Matrix Upgrade                                      #
# --------------------------------------------------------------------------- #

def test_11_matrix_presets_4_disciplines_and_default_compat(isolated_env) -> None:
    client = isolated_env["client"]
    resp = client.get("/api/library/matrix-presets")
    assert resp.status_code == 200
    presets = resp.json()["presets"]
    assert len(presets) == 4
    default_p = next(p for p in presets if p.get("is_default"))
    assert default_p["columns"] == list(lit_library.DEFAULT_MATRIX_COLUMNS)
    assert all(p.get("label") and p.get("discipline") and len(p["columns"]) == 5 for p in presets)


def test_12_matrix_cell_edit_preserves_original_and_provenance(isolated_env) -> None:
    client = isolated_env["client"]
    proj = _create_seeded_project(isolated_env["tmp_path"], "Matrix Edit Proj")
    pid = proj["id"]
    p1 = storage.upsert_project_paper(pid, {"title": "Paper One", "year": 2026})
    mat = _seed_matrix(pid, p1["id"])
    col_unver = mat["columns"][1]

    # Single-cell Track 7D contract (using `note` alias)
    r_patch = client.patch(
        f"/api/projects/{pid}/library/matrices/{mat['id']}/cells",
        json={
            "paper_id": p1["id"],
            "column": col_unver,
            "value": "CO2RR at -0.85 V vs RHE (人工核对修订)",
            "verified": True,
            "note": "已对照 SI Table S2 核实",
        },
    )
    assert r_patch.status_code == 200
    body = r_patch.json()
    assert body["ok"] is True
    cell = body["cell"]
    assert cell["original_value"] == "CO2 reduction at -0.8 V vs RHE"
    assert cell["value"] == "CO2RR at -0.85 V vs RHE (人工核对修订)"
    assert cell["source_quote"] == "Evaluated at -0.8 V vs RHE in 0.1 M KHCO3."
    assert cell["page_number"] == 4
    assert cell["verified"] is True
    assert cell["manual_verified"] is True
    assert cell["flag_note"] == "已对照 SI Table S2 核实"


def test_13_matrix_append_papers_preserves_existing_verified_cells(isolated_env) -> None:
    proj = _create_seeded_project(isolated_env["tmp_path"], "Matrix Append Proj")
    pid = proj["id"]
    p1 = storage.upsert_project_paper(pid, {"title": "Paper One", "year": 2025})
    p2 = storage.upsert_project_paper(
        pid,
        {
            "title": "Paper Two",
            "year": 2026,
            "abstract": "Bi-based catalyst achieved 91% formate selectivity.",
        },
    )
    mat = _seed_matrix(pid, p1["id"])
    col0 = mat["columns"][0]

    # Manually edit p1 cell first
    matrix_engine.update_matrix_cells(
        pid,
        mat["id"],
        [{"paper_id": p1["id"], "column": col0, "value": "人工锁定值", "verified": True}],
    )

    async def fake_empty_llm(_prompt: str) -> str:
        return ""

    res = asyncio.run(
        matrix_engine.append_papers_to_matrix(
            pid, mat["id"], [p1["id"], p2["id"]], llm_fn=fake_empty_llm
        )
    )
    assert res["ok"] is True
    assert res["added"] == 1
    assert res["added_paper_ids"] == [p2["id"]]
    assert res["skipped_paper_ids"] == [p1["id"]]

    rows_by_id = {r["paper_id"]: r for r in res["matrix"]["rows"]}
    assert rows_by_id[p1["id"]]["cells"][col0]["value"] == "人工锁定值"
    assert rows_by_id[p1["id"]]["cells"][col0]["manual_verified"] is True
    assert p2["id"] in rows_by_id


def test_14_matrix_export_csv_markdown_latex_booktabs(isolated_env) -> None:
    client = isolated_env["client"]
    proj = _create_seeded_project(isolated_env["tmp_path"], "Matrix Export Proj")
    pid = proj["id"]
    p1 = storage.upsert_project_paper(pid, {"title": "Cu_Catalyst & 100% FE #1", "year": 2026})
    mat = _seed_matrix(pid, p1["id"], title="Cu_Catalyst & 100% FE #1")

    r_csv = client.get(f"/api/projects/{pid}/library/matrices/{mat['id']}/export?format=csv")
    assert r_csv.status_code == 200
    assert r_csv.content.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM
    assert "Cu-N-C" in r_csv.text

    r_md = client.get(f"/api/projects/{pid}/library/matrices/{mat['id']}/export?format=markdown")
    assert r_md.status_code == 200
    assert "| 文献 | 年份 |" in r_md.text
    assert "*(待核)*" in r_md.text

    r_tex = client.get(f"/api/projects/{pid}/library/matrices/{mat['id']}/export?format=latex")
    assert r_tex.status_code == 200
    tex = r_tex.text
    assert r"\toprule" in tex and r"\midrule" in tex and r"\bottomrule" in tex
    assert r"\&" in tex and r"\%" in tex and r"\#" in tex and r"\_" in tex
    assert "% [Audit Row 1 |" in tex

    r_bad = client.get(f"/api/projects/{pid}/library/matrices/{mat['id']}/export?format=docx")
    assert r_bad.status_code == 400


# --------------------------------------------------------------------------- #
# 4. pub_figure CJK + \u207b / \u2082 glyph fallback, show_title & 400 guards #
# --------------------------------------------------------------------------- #

def test_15_pub_figure_cjk_and_unicode_sup_sub_300dpi(isolated_env) -> None:
    assert any("msyh" in c.lower() or "pingfang" in c.lower() or "noto" in c.lower() for c in pub_figure._CJK_FONT_CANDIDATES)
    assert len(pub_figure._SYMBOL_FONT_CANDIDATES) >= 3

    mixed_text = "CO\u2082 电流密度 (mA cm\u207b\u00b2)"
    segs = pub_figure._segment_by_font(mixed_text, 24.0)
    assert len(segs) >= 1
    rendered_chars = "".join(s[0] for s in segs)
    # Either native glyph or clean ASCII fallback decomposition
    assert "CO" in rendered_chars and "电流密度" in rendered_chars

    spec = {
        "figure_type": "scatter_fit",
        "title": "CO\u2082 还原性能 (mA cm\u207b\u00b2)",
        "show_title": True,
        "x_label": "电压 (V vs RHE)",
        "y_label": "j (mA cm\u207b\u00b2) · CO\u2082",
        "data": {
            "x": [0.1, 0.2, 0.3, 0.4],
            "y": [1.2, 2.5, 3.8, 5.0],
            "fit_x": [0.1, 0.2, 0.3, 0.4],
            "fit_y": [1.2, 2.5, 3.8, 5.0],
        },
    }
    res = pub_figure.render_publication_figure(spec)
    assert res["ok"] is True
    assert "Segoe UI" in res["svg"]
    assert "PingFang SC" in res["svg"]
    assert "CO\u2082 还原性能" in res["svg"]

    png_bytes = pub_figure.render_png_preview_bytes(spec, dpi=300)
    assert png_bytes.startswith(b"\x89PNG")
    img = Image.open(io.BytesIO(png_bytes))
    assert img.width > 900 and img.height > 600


def test_16_pub_figure_show_title_default_false(isolated_env) -> None:
    spec_default = {
        "figure_type": "scatter_fit",
        "title": "Hidden Title Marker",
        "data": {"x": [1, 2, 3], "y": [2, 4, 6], "fit_x": [1, 2, 3], "fit_y": [2, 4, 6]},
    }
    r_off = pub_figure.render_publication_figure(spec_default)
    assert r_off["ok"] is True
    assert "Hidden Title Marker" not in r_off["svg"]

    r_on = pub_figure.render_publication_figure({**spec_default, "show_title": True})
    assert r_on["ok"] is True
    assert "Hidden Title Marker" in r_on["svg"]


def test_17_pub_figure_multi_panel_with_show_title(isolated_env) -> None:
    spec = {
        "figure_type": "multi_panel",
        "title": "复合图总标题 CO\u2082",
        "show_title": True,
        "data": {
            "panels": [
                {"figure_type": "scatter_fit", "data": {"x": [1, 2, 3], "y": [1, 2, 3], "fit_x": [1, 2, 3], "fit_y": [1, 2, 3]}},
                {"figure_type": "group_comparison", "data": {"groups": [{"label": "A", "values": [1, 2, 3]}, {"label": "B", "values": [4, 5, 6]}]}},
            ]
        },
    }
    res = pub_figure.render_publication_figure(spec)
    assert res["ok"] is True
    assert "复合图总标题" in res["svg"]


def test_18_figures_api_malformed_specs_return_400_not_500(isolated_env) -> None:
    client = isolated_env["client"]
    bad_specs = [
        {"figure_type": "group_comparison", "data": {"groups": {}}},
        {"figure_type": "group_comparison", "data": {"groups": [{"label": "A", "values": []}]}},
        {"figure_type": "kinetics_isotherm", "data": {"series": {}}},
        {"figure_type": "unknown_kind", "data": {}},
        {"figure_type": "scatter_fit", "data": "not_a_dict"},
        "not_even_a_dict",
    ]
    for bad in bad_specs:
        r_ren = client.post("/api/figures/render", json={"spec": bad})
        assert r_ren.status_code == 400, f"Expected 400 for render {bad!r}, got {r_ren.status_code}"
        r_png = client.post("/api/figures/export-png", json={"spec": bad, "dpi": 300})
        assert r_png.status_code == 400, f"Expected 400 for export-png {bad!r}, got {r_png.status_code}"

    valid_spec = {"figure_type": "scatter_fit", "data": {"x": [1, 2, 3], "y": [1, 2, 3]}}
    for bad_dpi in (True, False, 0, 10, 1201, "abc"):
        r_dpi = client.post("/api/figures/export-png", json={"spec": valid_spec, "dpi": bad_dpi})
        assert r_dpi.status_code == 400, f"Expected 400 for dpi={bad_dpi!r}, got {r_dpi.status_code}"


def test_19_figures_export_png_valid_300dpi(isolated_env) -> None:
    client = isolated_env["client"]
    spec = {
        "figure_type": "group_comparison",
        "x_label": "催化剂",
        "y_label": "j (mA cm\u207b\u00b2)",
        "data": {
            "groups": [
                {"label": "对照", "values": [10.1, 11.2, 9.8]},
                {"label": "Cu-N\u2084", "values": [24.5, 25.1, 23.9]},
            ]
        },
    }
    resp = client.post("/api/figures/export-png", json={"spec": spec, "dpi": 300, "filename": "co2rr_fig"})
    assert resp.status_code == 200
    assert resp.headers["content-type"] == "image/png"
    assert resp.content.startswith(b"\x89PNG")
    assert "co2rr_fig_300dpi.png" in resp.headers.get("content-disposition", "")


# --------------------------------------------------------------------------- #
# 5. stats_booktabs (tests, model fits & Track 7D direct table)                #
# --------------------------------------------------------------------------- #

def test_20_stats_booktabs_for_statistical_tests(isolated_env) -> None:
    client = isolated_env["client"]
    cases = [
        ("ttest_independent", {"a": [1.0, 1.2, 1.1, 0.9], "b": [2.5, 2.7, 2.6, 2.8]}),
        ("anova_one_way", {"groups": [[1.0, 1.2, 1.1], [2.5, 2.7, 2.6], [4.0, 4.1, 3.9]]}),
        ("mann_whitney_u", {"a": [1, 2, 3, 4], "b": [5, 6, 7, 8]}),
        ("chi2_independence", {"table": [[20, 5], [6, 19]]}),
        ("pearson", {"x": [1, 2, 3, 4, 5], "y": [2.1, 3.9, 6.2, 7.8, 10.1]}),
    ]
    for test_type, data in cases:
        res = stats_engine.run_statistical_test(test_type, data)
        resp = client.post(
            "/api/stats/booktabs",
            json={"result": res, "title": f"{test_type} #1 & 95%_CI", "style": "nature"},
        )
        assert resp.status_code == 200, f"booktabs failed for {test_type}: {resp.text}"
        body = resp.json()
        assert body["ok"] is True
        tex = body["latex"]
        assert r"\toprule" in tex and r"\midrule" in tex and r"\bottomrule" in tex
        assert r"\_" in tex and r"\&" in tex and r"\%" in tex and r"\#" in tex
        assert "|" in body["markdown"]
        assert "," in body["csv"]


def test_21_stats_booktabs_for_model_fits(isolated_env) -> None:
    client = isolated_env["client"]
    x_lang = [1.0, 2.0, 5.0, 10.0, 20.0, 40.0]
    y_lang = [10.0 * 0.2 * v / (1.0 + 0.2 * v) for v in x_lang]
    fit = stats_engine.fit_scientific_model("langmuir", x_lang, y_lang, options={"C0": 40.0})
    resp = client.post(
        "/api/stats/booktabs",
        json={"result": fit, "title": "Langmuir Adsorption Fit", "label": "langmuir_fit"},
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["label"] == "tab:langmuir_fit"
    assert r"\toprule" in body["latex"]
    assert "R_L" in body["markdown"] or "R\\_L" in body["latex"]

    # Spectrum deconvolution
    xg = np.linspace(0, 10, 80)
    yg = 2.0 * np.exp(-((xg - 3.5) ** 2) / (2 * 0.5 ** 2)) + 1.5 * np.exp(-((xg - 6.5) ** 2) / (2 * 0.6 ** 2))
    spec_fit = stats_engine.fit_scientific_model("spectrum_deconvolution", xg.tolist(), yg.tolist(), options={"n_peaks": 2})
    r_spec = client.post("/api/stats/booktabs", json={"result": spec_fit})
    assert r_spec.status_code == 200
    assert "Peak 1" in r_spec.json()["latex"]


def test_22_stats_booktabs_direct_table_track7d_and_errors(isolated_env) -> None:
    client = isolated_env["client"]
    r_ok = client.post(
        "/api/stats/booktabs",
        json={
            "caption": "Table 1: Performance_100%",
            "label": "perf_tbl",
            "headers": ["Model", "Acc & F1", "p-value"],
            "rows": [["ProbeLab", "98.5%", "< 0.001 ***"], ["Baseline", "90.1%", "0.042 *"]],
            "alignments": ["l", "c", "r"],
            "note": "Values mean +/- SD",
        },
    )
    assert r_ok.status_code == 200
    body = r_ok.json()
    assert body["kind"] == "direct_table"
    assert r"\begin{tabular}{lcr}" in body["latex"]
    assert r"Performance\_100\%" in body["latex"]
    assert r"Acc \& F1" in body["latex"]

    assert client.post("/api/stats/booktabs", json={}).status_code == 400
    assert client.post("/api/stats/booktabs", json={"result": {}}).status_code == 400
