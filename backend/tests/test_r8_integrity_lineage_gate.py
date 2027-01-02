"""Round 8 Track 8A comprehensive offline unit & API tests.

Covers:
1. Warm-paper cold-start default alignment in ``app.config.AppearanceConfig``
2. Version-bound crystal verification & auto-invalidation on scientific edits
3. Persistent ``analysis_runs`` & ``entity_lineage`` (``data -> analysis -> figure``)
   with ``BEGIN IMMEDIATE`` busy-retry, lazy hash staleness check, ack refresh, and IDOR guards
4. Honest scientific verdict semantics in ``claim_entailment`` & ``precedent``
   (including ``chunk_id``/``bboxes`` passthrough compatible with legacy ``paper_chunks``)
5. Pure-Python zero-LLM pre-submission quality gate (all 6 check categories + IDOR)
"""
from __future__ import annotations

import asyncio
import datetime
import inspect
import json
import sqlite3
import sys
from pathlib import Path
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import config as app_config  # noqa: E402
from app import crystals as crystals_mod  # noqa: E402
from app import storage  # noqa: E402
from app.agents import claim_entailment, precedent, quality_gate  # noqa: E402
from app.agents import llm_client  # noqa: E402
from app.db import analysis_lineage, pdf_citations_jobs  # noqa: E402
from app.routers import crystals as crystals_router  # noqa: E402
from app.routers import figures_stats as figures_stats_router  # noqa: E402
from app.routers import lineage_gate as lineage_gate_router  # noqa: E402


@pytest.fixture()
def r8_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Isolated temporary PROBELAB_DATA_DIR, SQLite DB, and FastAPI test app."""
    data_dir = tmp_path / "r8_data"
    ws_dir = data_dir / "workspaces"
    data_dir.mkdir(parents=True, exist_ok=True)
    ws_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("PROBELAB_DATA_DIR", str(data_dir))
    monkeypatch.setattr(app_config, "RUNTIME_DIR", data_dir)
    monkeypatch.setattr(app_config, "WORKSPACES_DIR", ws_dir)
    monkeypatch.setattr(app_config, "CONFIG_PATH", data_dir / "config.json")
    monkeypatch.setattr(storage, "RUNTIME_DIR", data_dir)
    monkeypatch.setattr(storage, "DB_PATH", data_dir / "deeplab.sqlite3")
    monkeypatch.setattr(storage, "WORKSPACES_DIR", ws_dir)
    storage.init_db()
    analysis_lineage.init_analysis_lineage_tables()

    test_app = FastAPI()
    test_app.include_router(crystals_router.router)
    test_app.include_router(figures_stats_router.router)
    test_app.include_router(lineage_gate_router.router)
    client = TestClient(test_app)
    return {"client": client, "data_dir": data_dir, "tmp_path": tmp_path}


def _make_project(tmp_path: Path, name: str) -> dict[str, Any]:
    cwd = tmp_path / f"ws_{name.replace(' ', '_').lower()}"
    cwd.mkdir(parents=True, exist_ok=True)
    return storage.create_project(name=name, cwd=str(cwd), description=name)


def _make_paper(tmp_path: Path, project_id: str, title: str = "Test Manuscript") -> dict[str, Any]:
    _ = tmp_path
    return storage.create_paper_project(
        project_id=project_id,
        title=title,
    )


# ---------------------------------------------------------------------------
# 1. Warm paper cold-start default alignment
# ---------------------------------------------------------------------------

def test_01_appearance_config_warm_paper_defaults() -> None:
    ap = app_config.AppearanceConfig()
    assert ap.preset == "warm"
    assert ap.accent_color == "#1f1e1b"
    assert ap.surface_tint == "warm"
    assert ap.custom_bg == "#faf8f2"

    pub = app_config.public_config_dict(app_config.AppConfig())["appearance"]
    assert pub["preset"] == "warm"
    assert pub["accent_color"] == "#1f1e1b"
    assert pub["surface_tint"] == "warm"
    assert pub["custom_bg"] == "#faf8f2"


# ---------------------------------------------------------------------------
# 2. Version-bound crystal verification & invalidation
# ---------------------------------------------------------------------------

def test_02_crystal_idempotent_migration_on_legacy_table(r8_env) -> None:
    """Old DBs without content_sha256/verified_content_hash migrate idempotently."""
    with storage.get_conn() as conn:
        conn.execute("DROP TABLE IF EXISTS research_crystals")
        conn.execute(
            """
            CREATE TABLE research_crystals (
                id TEXT PRIMARY KEY,
                project_id TEXT NOT NULL DEFAULT 'default',
                scope TEXT NOT NULL DEFAULT 'project',
                crystal_type TEXT NOT NULL DEFAULT 'insight',
                status TEXT NOT NULL DEFAULT 'verified',
                source_kind TEXT NOT NULL DEFAULT 'research_note',
                title TEXT NOT NULL,
                content TEXT NOT NULL DEFAULT '',
                evidence_quote TEXT NOT NULL DEFAULT '',
                source_uri TEXT NOT NULL DEFAULT '',
                source_label TEXT NOT NULL DEFAULT '',
                citation_key TEXT NOT NULL DEFAULT '',
                supersedes_id TEXT NOT NULL DEFAULT '',
                tags_json TEXT NOT NULL DEFAULT '[]',
                pinned INTEGER NOT NULL DEFAULT 0,
                auto_recall INTEGER NOT NULL DEFAULT 1,
                usage_count INTEGER NOT NULL DEFAULT 0,
                created_at REAL NOT NULL,
                updated_at REAL NOT NULL
            )
            """
        )
        conn.execute(
            """
            INSERT INTO research_crystals (id, project_id, status, title, content, created_at, updated_at)
            VALUES ('cry_legacy0001', 'default', 'verified', 'Legacy Verified', 'Original content', 1.0, 1.0)
            """
        )

    # First read triggers migration and computes hash transparently
    legacy = crystals_mod.get_crystal("cry_legacy0001")
    assert legacy is not None
    assert len(legacy["content_sha256"]) == 64

    # Modifying scientific content of migrated verified crystal must invalidate it
    updated = crystals_mod.update_crystal("cry_legacy0001", content="Tampered content")
    assert updated is not None
    assert updated["status"] == "candidate"
    assert updated["verified_content_hash"] == ""
    assert updated["verification_invalidated"] is True
    assert updated["verification_invalidated_reason"] == "content_modified"


def test_03_crystal_verified_edit_auto_downgrades_unless_reverify_confirmed(r8_env) -> None:
    client = r8_env["client"]
    proj = _make_project(r8_env["tmp_path"], "Crystal Version Proj")
    pid = proj["id"]

    # Create a verified literature crystal
    r_create = client.post(
        "/api/crystals",
        json={
            "project_id": pid,
            "status": "verified",
            "source_kind": "literature_quote",
            "title": "Fe-N4 活性位点结论",
            "content": "表观速率常数 k = 0.45 min^-1",
            "evidence_quote": "XPS confirmed Fe-N4 sites with k = 0.45 min^-1.",
            "citation_key": "lin2024fe",
            "source_uri": "probelab://library/p1#page=2",
            "source_label": "DOI: 10.1021/test",
        },
    )
    assert r_create.status_code == 200
    c = r_create.json()["crystal"]
    orig_hash = c["content_sha256"]
    assert len(orig_hash) == 64
    assert c["verified_content_hash"] == orig_hash
    assert c["verification_invalidated"] is False
    assert c["verification_invalidated_reason"] == ""

    # 1) Non-scientific metadata edit (tags/pinned/auto_recall) keeps verified status intact
    r_meta = client.patch(
        f"/api/crystals/{c['id']}?project_id={pid}",
        json={"tags": ["kinetics", "Fe-N4"], "pinned": True},
    )
    assert r_meta.status_code == 200
    meta_body = r_meta.json()
    assert meta_body["crystal"]["status"] == "verified"
    assert meta_body["verification_invalidated"] is False
    assert meta_body["content_sha256"] == orig_hash

    # 2) Editing scientific content EVEN while sending status='verified' (without reverify_confirmed) MUST downgrade!
    r_tamper = client.patch(
        f"/api/crystals/{c['id']}?project_id={pid}",
        json={
            "content": "表观速率常数 k = 0.99 min^-1（已改写）",
            "status": "verified",
        },
    )
    assert r_tamper.status_code == 200
    tamper_body = r_tamper.json()
    assert tamper_body["verification_invalidated"] is True
    assert tamper_body["verification_invalidated_reason"] == "content_modified"
    assert tamper_body["content_sha256"] != orig_hash
    assert tamper_body["crystal"]["status"] == "candidate"
    assert tamper_body["crystal"]["verified_content_hash"] == ""
    assert tamper_body["crystal"]["verification_invalidated_reason"] == "content_modified"

    # 3) Explicit re-verification clears invalidation reason and binds new hash
    r_verify = client.patch(
        f"/api/crystals/{c['id']}?project_id={pid}",
        json={"status": "verified"},
    )
    assert r_verify.status_code == 200
    ver_body = r_verify.json()
    assert ver_body["crystal"]["status"] == "verified"
    assert ver_body["crystal"]["verified_content_hash"] == ver_body["content_sha256"]
    assert ver_body["verification_invalidated"] is False
    assert ver_body["verification_invalidated_reason"] == ""

    # 4) Simultaneous content edit + status='verified' + reverify_confirmed=True is allowed
    r_reverify = client.patch(
        f"/api/crystals/{c['id']}?project_id={pid}",
        json={
            "evidence_quote": "Updated verbatim quote from page 3.",
            "status": "verified",
            "reverify_confirmed": True,
        },
    )
    assert r_reverify.status_code == 200
    rev_body = r_reverify.json()
    assert rev_body["crystal"]["status"] == "verified"
    assert rev_body["verification_invalidated"] is False
    assert rev_body["crystal"]["verified_content_hash"] == rev_body["content_sha256"]
    assert rev_body["content_sha256"] != tamper_body["content_sha256"]


# ---------------------------------------------------------------------------
# 3. Analysis runs persistence, lineage stale detection, ack & IDOR
# ---------------------------------------------------------------------------

def test_04_busy_retry_recovers_from_transient_sqlite_lock() -> None:
    attempts = {"n": 0}

    def flaky():
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise sqlite3.OperationalError("database is locked")
        return "recovered"

    assert analysis_lineage.run_with_busy_retry(flaky, max_attempts=5, base_delay=0.005) == "recovered"
    assert attempts["n"] == 3


def test_05_stats_run_fit_persistence_repro_and_idor(r8_env) -> None:
    client = r8_env["client"]
    proj_a = _make_project(r8_env["tmp_path"], "Stats Proj A")
    proj_b = _make_project(r8_env["tmp_path"], "Stats Proj B")

    # 1) Legacy call without project_id remains 100% compatible and unpersisted
    r_legacy = client.post(
        "/api/stats/run",
        json={"test_type": "ttest_independent", "data": {"a": [1.0, 1.2, 1.1], "b": [3.0, 3.2, 3.1]}},
    )
    assert r_legacy.status_code == 200
    assert "persisted" not in r_legacy.json()
    assert "analysis_run_id" not in r_legacy.json()

    # 2) Persisted statistical test run
    r_stat = client.post(
        "/api/stats/run",
        json={
            "test_type": "ttest_independent",
            "data": {"a": [1.0, 1.2, 1.1, 0.9], "b": [2.8, 3.1, 2.9, 3.0]},
            "project_id": proj_a["id"],
            "dataset_label": "Control vs Fe-N4",
        },
    )
    assert r_stat.status_code == 200
    stat_body = r_stat.json()
    assert stat_body["persisted"] is True
    assert stat_body["analysis_run_id"].startswith("arun_")
    assert len(stat_body["data_sha256"]) == 64

    # 3) Persisted curve fit run
    x = [1.0, 2.0, 5.0, 10.0, 20.0]
    y = [15.0 * 0.25 * v / (1.0 + 0.25 * v) for v in x]
    r_fit = client.post(
        "/api/stats/fit",
        json={
            "model_type": "langmuir",
            "x": x,
            "y": y,
            "options": {"C0": 20.0},
            "project_id": proj_a["id"],
            "dataset_label": "Langmuir Isotherm Batch 1",
        },
    )
    assert r_fit.status_code == 200
    fit_body = r_fit.json()
    assert fit_body["persisted"] is True
    assert fit_body["analysis_run_id"].startswith("arun_")
    assert len(fit_body["data_sha256"]) == 64

    # 4) List & fetch single run for proj_a
    r_list = client.get(f"/api/projects/{proj_a['id']}/analysis-runs")
    assert r_list.status_code == 200
    list_body = r_list.json()
    assert list_body["total"] == 2
    assert len(list_body["items"]) == 2

    r_get = client.get(f"/api/projects/{proj_a['id']}/analysis-runs/{stat_body['analysis_run_id']}")
    assert r_get.status_code == 200
    item = r_get.json()["item"]
    assert item["id"] == stat_body["analysis_run_id"]
    assert item["dataset_label"] == "Control vs Fe-N4"
    assert item["data_sha256"] == stat_body["data_sha256"]
    assert "result" in item and isinstance(item["result"], dict)
    assert item["repro_code"]

    # 5) Cross-project IDOR strictly blocked (404)
    r_idor = client.get(f"/api/projects/{proj_b['id']}/analysis-runs/{stat_body['analysis_run_id']}")
    assert r_idor.status_code == 404


def test_06_data_analysis_figure_lineage_stale_all_four_kinds_and_ack(r8_env) -> None:
    client = r8_env["client"]
    proj_a = _make_project(r8_env["tmp_path"], "Lineage Proj A")
    proj_b = _make_project(r8_env["tmp_path"], "Lineage Proj B")
    pid = proj_a["id"]
    paper = _make_paper(r8_env["tmp_path"], pid, "Lineage Paper")
    paper_b = _make_paper(r8_env["tmp_path"], proj_b["id"], "Other Proj Paper")

    # 1) Create analysis run & export figure to paper with analysis_run_id
    r_stat = client.post(
        "/api/stats/run",
        json={
            "test_type": "ttest_independent",
            "data": {"a": [1.0, 1.1, 1.2], "b": [2.5, 2.6, 2.7]},
            "project_id": pid,
            "dataset_label": "Catalyst Kinetic Runs",
        },
    )
    run_id = r_stat.json()["analysis_run_id"]

    fig_spec = {
        "figure_type": "group_comparison",
        "title": "Kinetic Comparison",
        "data": {
            "groups": [
                {"label": "Control", "values": [1.0, 1.1, 1.2]},
                {"label": "Catalyst", "values": [2.5, 2.6, 2.7]},
            ]
        },
    }

    # Cross-project analysis_run_id on save-to-paper must be rejected with 403
    r_cross = client.post(
        "/api/figures/save-to-paper",
        json={"paper_id": paper_b["id"], "spec": fig_spec, "analysis_run_id": run_id},
    )
    assert r_cross.status_code == 403

    r_save = client.post(
        "/api/figures/save-to-paper",
        json={
            "paper_id": paper["id"],
            "spec": fig_spec,
            "label": "fig:kinetics",
            "analysis_run_id": run_id,
        },
    )
    assert r_save.status_code == 200
    save_body = r_save.json()
    edge_run_id = save_body["lineage_edge_id"]
    assert edge_run_id.startswith("lin_")

    # Seed the remaining 3 source kinds: crystal, paper (library), matrix_cell
    cry = crystals_mod.create_crystal(
        project_id=pid, status="verified", title="Crystal Source", content="v1"
    )
    edge_cry = analysis_lineage.record_lineage_edge(
        project_id=pid,
        source_kind="crystal",
        source_id=cry["id"],
        source_label=cry["title"],
        target_kind="paper_project",
        target_id=paper["id"],
        target_label=paper["title"],
    )

    lib_paper = storage.upsert_project_paper(
        pid, {"title": "Ref Paper v1", "year": 2025, "doi": "10.1000/lin.1", "bibtex_key": "lin2025"}
    )
    edge_paper = analysis_lineage.record_lineage_edge(
        project_id=pid,
        source_kind="paper",
        source_id=lib_paper["id"],
        source_label=lib_paper["title"],
        target_kind="paper_project",
        target_id=paper["id"],
        target_label=paper["title"],
    )

    mat = storage.save_literature_matrix(
        project_id=pid,
        title="Matrix v1",
        columns=["指标"],
        rows=[{"paper_id": lib_paper["id"], "cells": {"指标": {"value": "92%", "verified": True}}}],
        verification_summary={"total": 1, "verified": 1, "unverified": 0},
        extraction_mode="rcs_verified",
    )
    cell_sid = f"{mat['id']}::{lib_paper['id']}::指标"
    edge_cell = analysis_lineage.record_lineage_edge(
        project_id=pid,
        source_kind="matrix_cell",
        source_id=cell_sid,
        source_label="Matrix/指标",
        target_kind="paper_project",
        target_id=paper["id"],
        target_label=paper["title"],
    )

    # Initially 0 stale edges
    r_stale0 = client.get(f"/api/projects/{pid}/lineage/stale")
    assert r_stale0.status_code == 200
    assert r_stale0.json()["stale_count"] == 0

    # Mutate all 4 upstream sources
    with storage.get_conn() as conn:
        conn.execute(
            "UPDATE analysis_runs SET data_sha256 = ? WHERE id = ?",
            ("f" * 64, run_id),
        )
        conn.execute(
            "UPDATE project_papers SET title = 'Ref Paper v2 Revised' WHERE id = ?",
            (lib_paper["id"],),
        )
        conn.execute(
            "UPDATE literature_matrices SET rows_json = ? WHERE id = ?",
            (
                json.dumps(
                    [{"paper_id": lib_paper["id"], "cells": {"指标": {"value": "98%", "verified": True}}}],
                    ensure_ascii=False,
                ),
                mat["id"],
            ),
        )
    crystals_mod.update_crystal(cry["id"], content="v2 modified")

    # Lazy check detects all 4 stale edges
    r_stale4 = client.get(f"/api/projects/{pid}/lineage/stale")
    assert r_stale4.status_code == 200
    stale_body = r_stale4.json()
    assert stale_body["stale_count"] == 4
    stale_ids = {item["id"] for item in stale_body["items"]}
    assert stale_ids == {edge_run_id, edge_cry["id"], edge_paper["id"], edge_cell["id"]}

    # Cross-project ack must be rejected with 404
    assert client.post(f"/api/projects/{proj_b['id']}/lineage/{edge_run_id}/ack").status_code == 404

    # Ack all 4 edges -> stale_count drops back to 0
    for eid in (edge_run_id, edge_cry["id"], edge_paper["id"], edge_cell["id"]):
        r_ack = client.post(f"/api/projects/{pid}/lineage/{eid}/ack")
        assert r_ack.status_code == 200
        assert r_ack.json()["ok"] is True
        assert r_ack.json()["id"] == eid

    r_after = client.get(f"/api/projects/{pid}/lineage/stale")
    assert r_after.status_code == 200
    assert r_after.json()["stale_count"] == 0


# ---------------------------------------------------------------------------
# 4. Honest scientific verdict semantics (claim_entailment & precedent)
# ---------------------------------------------------------------------------

def test_07_claim_entailment_honest_offline_semantics_and_bboxes(r8_env) -> None:
    proj = _make_project(r8_env["tmp_path"], "Entailment Honesty")
    pid = proj["id"]
    paper = storage.upsert_project_paper(
        pid,
        {
            "title": "Spinel Peroxymonosulfate Catalysis",
            "authors": ["Wang, Lei"],
            "year": 2025,
            "doi": "10.1000/honest.1",
            "fulltext_status": "ready",
            "chunk_count": 2,
        },
    )
    bib = "@article{wang2025, title={Spinel Peroxymonosulfate Catalysis}, author={Wang, Lei}, year={2025}, doi={10.1000/honest.1}}"
    tex = "\n".join(
        [
            r"Nitrogen doping improved spinel catalyst stability during aqueous oxidation \cite{wang2025}.",
            r"The spinel system reached 96.4\% pollutant removal within 30 min \cite{wang2025}.",
        ]
    )

    # 1) Legacy DB without bbox_json column must work smoothly and pass inline chunk_id/bboxes
    chunks = {
        paper["id"]: [
            {
                "id": "chk_qual_1",
                "page_number": 3,
                "source_scope": "fulltext",
                "text": "Nitrogen doping improved spinel catalyst stability during aqueous oxidation cycles.",
                "bboxes": [{"x0": 72.0, "y0": 510.0, "x1": 480.0, "y1": 524.0}],
            },
            {
                "id": "chk_num_2",
                "page_number": 4,
                "source_scope": "fulltext",
                "text": "The spinel system reached 96.4% pollutant removal within 30 min.",
            },
        ]
    }
    report = claim_entailment.audit_paper_citations(tex, bib, [paper], chunks)
    assert report["verification_mode"] == "deterministic_rule"
    assert len(report["claims"]) == 2
    for cl in report["claims"]:
        assert cl["verdict"] == "supported"
        assert cl["verification_mode"] == "deterministic_rule"
        assert cl["display_verdict_label"] == "规则一致（非语义证实）"
        assert cl["confidence"] <= 0.68
        assert "语义高度吻合" not in cl["rationale"]
        assert "离线规则一致（未发现数值或否定方向冲突，未经语义模型/人工证实）" in cl["rationale"]
    assert report["claims"][0]["evidence"][0]["chunk_id"] == "chk_qual_1"
    assert report["claims"][0]["evidence"][0]["bboxes"] == [{"x0": 72.0, "y0": 510.0, "x1": 480.0, "y1": 524.0}]
    assert report["claims"][1]["evidence"][0]["chunk_id"] == "chk_num_2"
    assert report["claims"][1]["evidence"][0]["bboxes"] == []

    # 2) DB WITH bbox_json column in paper_chunks automatically enriches bboxes by chunk_id
    with storage.get_conn() as conn:
        cols = {str(r[1]) for r in conn.execute("PRAGMA table_info(paper_chunks)").fetchall()}
        if "bbox_json" not in cols:
            conn.execute("ALTER TABLE paper_chunks ADD COLUMN bbox_json TEXT NOT NULL DEFAULT '[]'")
        conn.execute(
            """
            INSERT INTO paper_chunks (id, paper_id, project_id, page_number, chunk_index, section, source_scope, text, char_start, char_end, created_at, bbox_json)
            VALUES ('chk_num_2', ?, ?, 4, 1, 'Results', 'fulltext', 'The spinel system reached 96.4% pollutant removal within 30 min.', 0, 64, 1.0, ?)
            """,
            (paper["id"], pid, json.dumps([[10, 20, 300, 40]])),
        )
    report_db_bbox = claim_entailment.audit_paper_citations(tex, bib, [paper], chunks)
    assert report_db_bbox["claims"][1]["evidence"][0]["bboxes"] == [[10, 20, 300, 40]]

    # 3) When LLM judge runs and is accepted (not local_only), verification_mode becomes llm_verified
    cfg = app_config.load_config()
    cfg.privacy.mode = "shield"
    app_config.save_config(cfg)
    report_llm = claim_entailment.audit_paper_citations(
        tex,
        bib,
        [paper],
        chunks,
        llm_judge_fn=lambda _c, _ev: {
            "verdict": "supported",
            "confidence": 0.89,
            "rationale": "LLM verified exact semantic entailment.",
            "quote_index": 0,
        },
        local_only=False,
    )
    assert report_llm["verification_mode"] == "llm_verified"
    assert report_llm["claims"][0]["verification_mode"] == "llm_verified"
    assert report_llm["claims"][0]["display_verdict_label"] == "语义模型初核一致"


def test_08_precedent_non_llm_novelty_confidence_capped_and_non_monotonic(r8_env, monkeypatch) -> None:
    cfg = app_config.load_config()
    cfg.privacy.mode = "shield"
    app_config.save_config(cfg)
    proj = _make_project(r8_env["tmp_path"], "Precedent Honesty")

    async def search_zero_overlap(_executor, args):
        return {
            "query": args["query"],
            "counts": {"OpenAlex": 3},
            "errors": {},
            "warnings": [],
            "papers": [
                {"title": "Alpine glacier hydrology telemetry", "year": 2024, "abstract": "Glacier melt measurements."},
                {"title": "Medieval manuscript ink spectroscopy", "year": 2023, "abstract": "Iron gall ink spectra."},
                {"title": "Deep sea coral taxonomy review", "year": 2022, "abstract": "Benthic species catalog."},
            ],
        }

    async def search_moderate_low_overlap(_executor, args):
        return {
            "query": args["query"],
            "counts": {"OpenAlex": 3},
            "errors": {},
            "warnings": [],
            "papers": [
                {
                    "title": "Acoustic metamaterial phased-array wave attenuation",
                    "year": 2024,
                    "abstract": "Acoustic metamaterial phased-array structures for marine environments.",
                },
                {"title": "Hydrogel sensor fabrication overview", "year": 2023, "abstract": "Polymer hydrogel matrix."},
                {"title": "Deep sea coral taxonomy review", "year": 2022, "abstract": "Benthic species catalog."},
            ],
        }

    idea = "Acoustic metamaterial phased-array with CRISPR-Cas13 hydrogel biosensor for hydrothermal vent biofilm telemetry"

    monkeypatch.setattr(precedent.literature, "search", search_zero_overlap)
    res_zero = asyncio.run(precedent.check_precedent(proj["id"], idea_text=idea, use_llm=False))

    monkeypatch.setattr(precedent.literature, "search", search_moderate_low_overlap)
    res_low = asyncio.run(precedent.check_precedent(proj["id"], idea_text=idea, use_llm=False))

    assert res_zero["novelty_verdict"] == "high_novelty"
    assert res_low["novelty_verdict"] == "high_novelty"
    assert res_zero["precedents"][0]["overlap_score"] < res_low["precedents"][0]["overlap_score"]
    # Lower overlap MUST NOT monotonically raise novelty confidence!
    assert res_zero["confidence"] <= res_low["confidence"]
    assert res_zero["confidence"] <= 0.65
    assert res_low["confidence"] <= 0.65
    assert "不构成全局首创证明" in res_zero["novelty_caveat"]
    assert "不构成全局首创证明" in res_low["novelty_caveat"]


# ---------------------------------------------------------------------------
# 5. Pure-Python zero-LLM pre-submission quality gate (all 6 checks + IDOR)
# ---------------------------------------------------------------------------

def test_09_quality_gate_clean_paper_passes_all_six_checks(r8_env) -> None:
    client = r8_env["client"]
    proj = _make_project(r8_env["tmp_path"], "QG Clean Proj")
    pid = proj["id"]
    paper = _make_paper(r8_env["tmp_path"], pid, "Clean Submission Paper")

    storage.upsert_project_paper(
        pid,
        {
            "title": "Clean Spinel Catalysis",
            "authors": ["Wang, Lei"],
            "year": 2025,
            "doi": "10.1000/clean.1",
            "bibtex_key": "wang2025clean",
        },
    )
    verified_cry = crystals_mod.create_crystal(
        project_id=pid,
        status="verified",
        title="已核验核心常数",
        content="k_obs = 0.45 min^-1",
    )
    storage.create_paper_figure(
        paper_id=paper["id"],
        label="fig:kinetics",
        title="Reaction Kinetics",
        file_path="figures/kinetics.png",
        caption="Kinetic profiles of pollutant degradation.",
    )
    storage.update_paper_project(
        paper["id"],
        manuscript_tex=(
            "\\begin{document}\n"
            f"As shown in Fig.~\\ref{{fig:kinetics}}, results agree with \\cite{{wang2025clean}} "
            f"(see probelab://crystal/{verified_cry['id']}).\n"
            "\\end{document}\n"
        ),
        references_bib=(
            "@article{wang2025clean,\n"
            "  title = {Clean Spinel Catalysis},\n"
            "  author = {Wang, Lei},\n"
            "  year = {2025},\n"
            "  doi = {10.1000/clean.1}\n"
            "}\n"
        ),
    )

    resp = client.post(f"/api/papers/{paper['id']}/quality-gate", json={"project_id": pid})
    assert resp.status_code == 200
    body = resp.json()
    assert body["paper_id"] == paper["id"]
    assert body["verdict"] == "pass"
    assert body["summary"] == {"passed": 6, "warnings": 0, "blockers": 0}
    assert len(body["checks"]) == 6
    assert all(c["severity"] == "pass" for c in body["checks"])


def test_10_quality_gate_triggers_all_six_checks_and_redacts_secrets_and_idor(r8_env) -> None:
    client = r8_env["client"]
    proj_a = _make_project(r8_env["tmp_path"], "QG Dirty A")
    proj_b = _make_project(r8_env["tmp_path"], "QG Other B")
    pid = proj_a["id"]
    paper = _make_paper(r8_env["tmp_path"], pid, "Dirty Paper")

    # Seed candidate crystal and invalidated crystal
    cand_cry = crystals_mod.create_crystal(
        project_id=pid, status="candidate", title="候选结晶", content="draft claim"
    )
    inv_cry = crystals_mod.create_crystal(
        project_id=pid, status="verified", title="曾核验结晶", content="v1"
    )
    crystals_mod.update_crystal(inv_cry["id"], content="v2 modified")

    # Seed stale lineage edge
    run = analysis_lineage.create_analysis_run(
        project_id=pid,
        kind="stats_test",
        test_type="ttest_independent",
        data_sha256="a" * 64,
        result={"p": 0.01},
    )
    edge = analysis_lineage.record_lineage_edge(
        project_id=pid,
        source_kind="analysis_run",
        source_id=run["id"],
        source_label="Dataset 1",
        target_kind="paper_figure",
        target_id="fig_1",
        target_label="fig:kinetics",
        recorded_source_sha256="a" * 64,
    )
    with storage.get_conn() as conn:
        conn.execute("UPDATE analysis_runs SET data_sha256 = ? WHERE id = ?", ("b" * 64, run["id"]))

    raw_sk = "sk-proj-SUPERSECRETKEY99887766"
    raw_bearer = "Bearer eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9"

    storage.update_paper_project(
        paper["id"],
        manuscript_tex=(
            "\\begin{document}\n"
            "We compare with prior studies \\cite{ghost2026,sparse2024}.\n"
            "See Fig.~\\ref{fig:broken_missing} for trends.\n"
            f"Using crystals probelab://crystal/{cand_cry['id']} and {inv_cry['id']}.\n"
            r"Raw data stored at C:\Users\researcher\private\exp.csv and /Users/researcher/secret.dat." + "\n"
            f"Debug header {raw_bearer} and key {raw_sk}.\n"
            "\\end{document}\n"
        ),
        references_bib="@article{sparse2024, title = {Title Only Entry Without Year Or Author}}",
    )

    # Cross-project IDOR on quality-gate -> 403
    assert (
        client.post(f"/api/papers/{paper['id']}/quality-gate", json={"project_id": proj_b["id"]}).status_code
        == 403
    )

    resp = client.post(f"/api/papers/{paper['id']}/quality-gate", json={"project_id": pid})
    assert resp.status_code == 200
    body = resp.json()
    assert body["verdict"] == "block"
    assert body["summary"]["blockers"] == 4
    assert body["summary"]["warnings"] == 2
    assert body["summary"]["passed"] == 0

    by_code = {c["code"]: c for c in body["checks"]}

    # 1) Dangling citation
    assert by_code["dangling_citations"]["severity"] == "block"
    assert any(it["bib_key"] == "ghost2026" for it in by_code["dangling_citations"]["items"])

    # 2) Broken figure ref
    assert by_code["broken_figure_refs"]["severity"] == "block"
    assert any(it["ref"] == "fig:broken_missing" for it in by_code["broken_figure_refs"]["items"])

    # 3) Incomplete bibliography (< 2/3)
    assert by_code["incomplete_bibliography"]["severity"] == "warn"
    assert any(
        it["bib_key"] == "sparse2024" and it["completeness"] == "1/3"
        for it in by_code["incomplete_bibliography"]["items"]
    )

    # 4) Unverified / invalidated crystals
    assert by_code["unverified_crystals"]["severity"] == "block"
    flagged_cids = {it["crystal_id"] for it in by_code["unverified_crystals"]["items"]}
    assert flagged_cids == {cand_cry["id"], inv_cry["id"]}

    # 5) Stale lineage
    assert by_code["stale_lineage"]["severity"] == "warn"
    assert any(it["edge_id"] == edge["id"] for it in by_code["stale_lineage"]["items"])

    # 6) Sensitive leak (paths + secrets) AND raw secrets MUST NOT appear unredacted in output!
    assert by_code["sensitive_leak"]["severity"] == "block"
    leak_types = {it["leak_type"] for it in by_code["sensitive_leak"]["items"]}
    assert {"local_abs_path", "api_key_sk", "bearer_token"} <= leak_types
    serialized = json.dumps(body, ensure_ascii=False)
    assert raw_sk not in serialized
    assert raw_bearer not in serialized

    # Verify warn-only verdict when only warnings remain (no blockers)
    paper_warn = _make_paper(r8_env["tmp_path"], pid, "Warn Only Paper")
    storage.update_paper_project(
        paper_warn["id"],
        manuscript_tex="\\begin{document}\nClean body citing \\cite{sparse2024}.\n\\end{document}\n",
        references_bib="@article{sparse2024, title = {Only Title}}",
    )
    r_warn = client.post(f"/api/papers/{paper_warn['id']}/quality-gate", json={"project_id": pid})
    assert r_warn.status_code == 200
    assert r_warn.json()["verdict"] == "warn"
    assert r_warn.json()["summary"]["blockers"] == 0
    assert r_warn.json()["summary"]["warnings"] == 2


# ---------------------------------------------------------------------------
# 6. R8H-BE Backend Hardening Tests (P0/P1) - Additional coverage
# ---------------------------------------------------------------------------


def test_11_today_global_usage_aggregation_infra_function(r8_env, monkeypatch: pytest.MonkeyPatch) -> None:
    """P0: 验证infra.py today_global聚合函数正确聚合所有会话。"""
    from app.agents import infra

    client = r8_env["client"]
    proj = _make_project(r8_env["tmp_path"], "Global Proj")

    conv1 = storage.create_conversation(title="Conv1", project_id=proj["id"])
    conv2 = storage.create_conversation(title="Conv2", project_id=proj["id"])

    # 生成多条usage日志
    for i in range(5):
        infra.log_model_usage(
            model="gpt-4o",
            conversation_id=conv1["id"],
            project_id=proj["id"],
            usage={"prompt_tokens": 100, "completion_tokens": 50, "total_tokens": 150},
        )
        infra.log_model_usage(
            model="gpt-4o",
            conversation_id=conv2["id"],
            project_id=proj["id"],
            usage={"prompt_tokens": 80, "completion_tokens": 40, "total_tokens": 120},
        )

    # today_global应聚合所有会话的provider_tokens
    today_start = datetime.datetime.now(datetime.timezone.utc).replace(
        hour=0, minute=0, second=0, microsecond=0
    ).timestamp()

    global_agg = pdf_citations_jobs.aggregate_usage_logs_since(today_start)
    # 10条 * (100+50) + 10条 * (80+40) = 1500 + 1200 = 2700
    # 实际provider_tokens是prompt_tokens + completion_tokens
    assert global_agg["provider_tokens"] >= 1350  # 5*150 + 5*120 = 1350
    assert global_agg["total_calls"] >= 10

    # today_conversation应只包含特定会话
    conv1_agg = pdf_citations_jobs.aggregate_usage_logs_for_conversation(conv1["id"], today_start)
    assert conv1_agg["total_calls"] >= 5
    assert conv1_agg["provider_tokens"] >= 5 * 150  # 5 * (100+50)


def test_12_lineage_batch_update_limit_and_oom_protection() -> None:
    """P1: 验证mark_dependents_stale的batch_size和max_updates参数。"""
    sig = inspect.signature(analysis_lineage.mark_dependents_stale)
    params = list(sig.parameters.keys())

    # batch_size和max_updates应是可选参数
    assert "batch_size" in params, "batch_size参数缺失"
    assert "max_updates" in params, "max_updates参数缺失"

    # 验证默认值
    assert sig.parameters["batch_size"].default is None
    assert sig.parameters["max_updates"].default == 10000


def test_13_lineage_mark_dependents_stale_batched_execution(r8_env) -> None:
    """P1: 验证 analysis_lineage.mark_dependents_stale 在小 batch_size 下完整标记全部下游边且不跳过行。"""
    proj = _make_project(r8_env["tmp_path"], "Batch Execution Proj")
    pid = proj["id"]
    for idx in range(5):
        analysis_lineage.record_lineage_edge(
            project_id=pid,
            source_kind="crystal",
            source_id="cry_batch_1",
            source_label="Crystal Batch",
            target_kind="paper_section",
            target_id=f"sec_{idx}",
            target_label=f"Section {idx}",
            recorded_source_sha256="1" * 64,
        )

    marked = analysis_lineage.mark_dependents_stale(
        source_kind="crystal",
        source_id="cry_batch_1",
        current_sha256="2" * 64,
        reason="crystal_edited",
        project_id=pid,
        batch_size=2,
        max_updates=10,
    )
    assert marked == 5
    with storage.get_conn() as conn:
        rows = conn.execute(
            "SELECT stale, reason FROM entity_lineage WHERE project_id = ?",
            (pid,),
        ).fetchall()
    assert len(rows) == 5
    assert all(int(r["stale"]) == 1 and r["reason"] == "crystal_edited" for r in rows)

