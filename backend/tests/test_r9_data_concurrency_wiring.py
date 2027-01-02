"""Round 9 Track 9D verification suite:
1. SQLite concurrency lock resistance (`PRAGMA busy_timeout=15000`, `run_with_busy_retry`,
   `schema_meta`, and 8 threads x 100 mixed read/write stress test with 0 locked errors).
2. Async non-blocking large PDF ingestion (`asyncio.to_thread` offloads parsing while
   concurrent event-loop coroutines keep ticking).
3. 520-paper full-chain library pagination & `quality_gate` zero false `unmapped_in_project_papers`.
4. Real `paper_studio.export_paper_docx` native Word OMML (`<m:oMath>`, `<m:oMathPara>`,
   `<m:f>`, `<m:sSup>`, `<m:rad>`, `<m:nary>`) + honest fallback on excessive nesting +
   sanitized `export_audit_manifest.json` inside `.zip` export.
5. End-to-end `app.main:app` HTTP integration: `/api/meta` 5 R9 capability flags,
   `POST /api/stats/advanced`, `POST /api/stats/repro-bundle`,
   `GET /api/projects/{pid}/analysis-runs/{rid}/repro-bundle` (incl. cross-project 403),
   `GET /api/papers/{paper_id}/export-readiness` (incl. 404/403 & stale lineage blocking),
   and `POST /api/figures/export-png` `OverflowError`/`FloatingPointError` -> HTTP 400.
"""
from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
import hashlib
import io
import json
import logging
from pathlib import Path
import re
import sqlite3
import sys
import threading
import time
from typing import Any
import xml.etree.ElementTree as ET
import zipfile

from fastapi.testclient import TestClient
from PIL import Image
import pytest

BACKEND_DIR = Path(__file__).resolve().parents[1]
if str(BACKEND_DIR) not in sys.path:
    sys.path.insert(0, str(BACKEND_DIR))

from app import config as app_config  # noqa: E402
from app import storage  # noqa: E402
from app.agents import (  # noqa: E402
    lit_library,
    omml_math,
    paper_studio,
    pub_figure,
    quality_gate,
)
from app.db import analysis_lineage  # noqa: E402
from app.main import app  # noqa: E402

M_NS = omml_math.MATH_NS


@pytest.fixture()
def r9d_env(monkeypatch: pytest.MonkeyPatch, tmp_path: Path):
    """Isolated temporary PROBELAB_DATA_DIR & SQLite database for Track 9D tests."""
    data_dir = (tmp_path / "r9d_data").resolve()
    ws_dir = (data_dir / "workspaces").resolve()
    data_dir.mkdir(parents=True, exist_ok=True)
    ws_dir.mkdir(parents=True, exist_ok=True)

    monkeypatch.setenv("PROBELAB_DATA_DIR", str(data_dir))
    monkeypatch.setattr(app_config, "DATA_ROOT", data_dir)
    monkeypatch.setattr(app_config, "RUNTIME_DIR", data_dir)
    monkeypatch.setattr(app_config, "WORKSPACES_DIR", ws_dir)
    monkeypatch.setattr(app_config, "CONFIG_PATH", data_dir / "config.json")
    monkeypatch.setattr(storage, "RUNTIME_DIR", data_dir)
    monkeypatch.setattr(storage, "DB_PATH", data_dir / "deeplab.sqlite3")
    monkeypatch.setattr(storage, "WORKSPACES_DIR", ws_dir)

    storage.init_db()
    return {"data_dir": data_dir, "ws_dir": ws_dir, "tmp_path": tmp_path}


def _make_project(tmp_path: Path, name: str) -> dict[str, Any]:
    cwd = (tmp_path / f"ws_{re.sub(r'[^a-z0-9]+', '_', name.lower())}").resolve()
    cwd.mkdir(parents=True, exist_ok=True)
    return storage.create_project(name=name, cwd=str(cwd), description=name)


def _save_png(path: Path, width_px: int = 1200, height_px: int = 900, dpi: int = 300) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    im = Image.new("RGB", (width_px, height_px), color=(236, 242, 248))
    im.save(path, format="PNG", dpi=(dpi, dpi))


# ---------------------------------------------------------------------------
# 1. SQLite Concurrency Lock Resistance, PRAGMA busy_timeout & schema_meta
# ---------------------------------------------------------------------------

def test_01_sqlite_busy_timeout_schema_meta_and_busy_retry(r9d_env) -> None:
    with storage.get_conn() as conn:
        busy_timeout = int(conn.execute("PRAGMA busy_timeout;").fetchone()[0])
        journal_mode = str(conn.execute("PRAGMA journal_mode;").fetchone()[0]).lower()
        meta_cols = [
            str(r["name"])
            for r in conn.execute("PRAGMA table_info(schema_meta);").fetchall()
        ]

    assert busy_timeout == 15000
    assert journal_mode == "wal"
    assert meta_cols == ["key", "value", "updated_at"]

    meta = storage.get_schema_meta("schema_version")
    assert meta is not None
    assert meta["value"] == storage.SCHEMA_VERSION
    assert meta["updated_at"].endswith("Z")

    # Idempotent re-init keeps schema_meta intact without altering existing tables
    storage.init_db()
    meta2 = storage.get_schema_meta("schema_version")
    assert meta2 is not None and meta2["value"] == storage.SCHEMA_VERSION

    # run_with_busy_retry succeeds after transient locked/busy errors
    attempts = {"n": 0}

    def _flaky_op() -> str:
        attempts["n"] += 1
        if attempts["n"] < 4:
            raise sqlite3.OperationalError("database is locked")
        return "ok"

    assert storage.run_with_busy_retry(_flaky_op, max_retries=8, base_delay=0.001) == "ok"
    assert attempts["n"] == 4

    # Exhausting max_retries re-raises OperationalError
    def _always_locked() -> None:
        raise sqlite3.OperationalError("database table is locked")

    with pytest.raises(sqlite3.OperationalError):
        storage.run_with_busy_retry(_always_locked, max_retries=2, base_delay=0.001)

    # Non-lock OperationalError fails immediately without burning retries
    syntax_calls = {"n": 0}

    def _bad_sql() -> None:
        syntax_calls["n"] += 1
        raise sqlite3.OperationalError("no such table: does_not_exist")

    with pytest.raises(sqlite3.OperationalError):
        storage.run_with_busy_retry(_bad_sql, max_retries=8, base_delay=0.001)
    assert syntax_calls["n"] == 1


def test_02_sqlite_8_threads_x_100_mixed_rw_zero_locked_errors(r9d_env) -> None:
    proj = _make_project(r9d_env["tmp_path"], "Concurrency Stress 8x100")
    pid = proj["id"]
    conv = storage.create_conversation(project_id=pid, title="Stress Conv")
    cid = conv["id"]

    n_threads = 8
    ops_per_thread = 100
    barrier = threading.Barrier(n_threads)

    def _worker(tid: int) -> dict[str, int]:
        barrier.wait()
        writes = 0
        reads = 0
        for idx in range(ops_per_thread):
            mod = idx % 4
            if mod == 0:
                storage.upsert_project_paper(
                    pid,
                    {
                        "title": f"Concurrent Paper T{tid} N{idx}",
                        "authors": [f"Researcher{tid}, A"],
                        "year": 2026,
                        "doi": f"10.1000/r9d.t{tid}.n{idx}",
                        "abstract": f"Stress payload thread={tid} idx={idx}",
                    },
                )
                writes += 1
            elif mod == 1:
                storage.add_message(
                    cid,
                    role="user" if idx % 2 else "assistant",
                    content=f"msg t={tid} i={idx}",
                )
                writes += 1
            elif mod == 2:
                _ = storage.list_project_papers(pid, limit=25, offset=0)
                _ = storage.count_project_papers(pid)
                reads += 1
            else:
                def _meta_touch() -> None:
                    with storage.get_conn() as conn:
                        conn.execute("BEGIN IMMEDIATE")
                        conn.execute(
                            """
                            INSERT INTO schema_meta (key, value, updated_at)
                            VALUES (?, ?, ?)
                            ON CONFLICT(key) DO UPDATE SET
                                value = excluded.value,
                                updated_at = excluded.updated_at
                            """,
                            (f"stress_t{tid}", str(idx), "2027-01-02T00:00:00Z"),
                        )

                storage.run_with_busy_retry(_meta_touch, max_retries=8)
                _ = storage.list_messages(cid)
                writes += 1
                reads += 1
        return {"writes": writes, "reads": reads}

    with ThreadPoolExecutor(max_workers=n_threads) as pool:
        futures = [pool.submit(_worker, tid) for tid in range(n_threads)]
        results = [f.result() for f in futures]

    assert len(results) == n_threads
    assert sum(r["writes"] for r in results) == n_threads * 75
    assert sum(r["reads"] for r in results) == n_threads * 50
    assert storage.count_project_papers(pid) == n_threads * 25
    assert len(storage.list_messages(cid)) == n_threads * 25


# ---------------------------------------------------------------------------
# 2. Async Large PDF Non-Blocking Ingestion Test
# ---------------------------------------------------------------------------

def test_03_async_large_pdf_ingest_does_not_block_event_loop(
    r9d_env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proj = _make_project(r9d_env["tmp_path"], "Async Large PDF")
    pid = proj["id"]
    worker_thread_ids: list[int] = []

    def _slow_large_pdf_parse(raw: bytes, *, include_blocks: bool = True) -> dict[str, Any]:
        worker_thread_ids.append(threading.get_ident())
        # Simulate heavy >100-page PDF parsing CPU work inside worker thread
        time.sleep(0.25)
        pages = [
            {
                "page_number": p,
                "text": f"Page {p} electrochemical kinetics data Fe-N4 k_obs={0.2 + p * 0.001:.3f} min^-1.",
                "page_width": 612.0,
                "page_height": 792.0,
                "is_two_column": True,
                "section": "Results" if p > 2 else "Introduction",
                "blocks": [
                    {
                        "block_id": f"p{p}_b0",
                        "page_number": p,
                        "column": "left",
                        "section": "Results",
                        "bbox": [0.08, 0.1, 0.45, 0.25],
                        "text": f"Page {p} electrochemical kinetics data Fe-N4 k_obs={0.2 + p * 0.001:.3f} min^-1.",
                    }
                ],
            }
            for p in range(1, 121)
        ]
        return {"pages": pages}

    monkeypatch.setattr(lit_library.pdf_struct, "parse_pdf_structured", _slow_large_pdf_parse)
    monkeypatch.setattr(
        lit_library,
        "_extract_pdf_metadata",
        lambda _raw: {"title": "120-Page Catalyst Handbook", "author": "Lin, Yue", "subject": "", "keywords": ""},
    )

    fake_pdf = b"%PDF-1.7\n% synthetic large pdf payload\n%%EOF\n"

    async def _run() -> tuple[dict[str, Any], int, int]:
        loop_tid = threading.get_ident()
        ticks = 0
        done = asyncio.Event()

        async def _ticker() -> None:
            nonlocal ticks
            while not done.is_set():
                ticks += 1
                await asyncio.sleep(0.015)

        ticker_task = asyncio.create_task(_ticker())
        try:
            res = await lit_library.ingest_local_pdf(
                pid,
                fake_pdf,
                filename="large_120p.pdf",
                metadata={"year": 2026, "doi": "10.1000/r9d.largepdf.120"},
            )
        finally:
            done.set()
            await ticker_task
        return res, ticks, loop_tid

    ingest_res, tick_count, main_loop_tid = asyncio.run(_run())

    assert ingest_res["ok"] is True
    assert ingest_res["page_count"] == 120
    assert ingest_res["chunk_count"] >= 120
    assert worker_thread_ids, "Expected parse_pdf_structured to be invoked"
    assert worker_thread_ids[0] != main_loop_tid, "PDF parsing must run in worker thread, not event loop thread"
    assert tick_count >= 8, f"Event loop was blocked during PDF parsing (ticks={tick_count})"


# ---------------------------------------------------------------------------
# 3. 520-Paper Full-Chain Verification & Pagination
# ---------------------------------------------------------------------------

def test_04_520_paper_library_pagination_and_quality_gate_zero_false_positive(r9d_env) -> None:
    proj = _make_project(r9d_env["tmp_path"], "Lib 520 Full Chain")
    pid = proj["id"]
    total = 520
    base_ts = time.time()

    with storage.get_conn() as conn:
        for idx in range(1, total + 1):
            ts = base_ts + idx * 0.001
            conn.execute(
                """
                INSERT INTO project_papers
                (id, project_id, title, authors_json, year, journal, doi, arxiv_id, pmid,
                 openalex_id, abstract, cited_by_count, oa_pdf_url, local_pdf_path,
                 source_type, fulltext_status, page_count, chunk_count, bibtex_key,
                 tags_json, created_at, updated_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, '', '', '', ?, ?, '', '', 'search', 'indexed', 4, 2, ?, '[]', ?, ?)
                """,
                (
                    f"p9d_{idx:04d}",
                    pid,
                    f"Catalytic Study {idx:04d}",
                    json.dumps([f"Author{idx:04d}, Lab"]),
                    2026,
                    "Journal of Scale",
                    f"10.1000/r9d.520.{idx:04d}",
                    f"Abstract text for item {idx:04d}.",
                    idx,
                    f"k{idx:04d}",
                    ts,
                    ts,
                ),
            )

    assert storage.count_project_papers(pid) == total
    listed_1000 = storage.list_project_papers(pid, limit=1000)
    assert len(listed_1000) == total
    keys_1000 = {p["bibtex_key"] for p in listed_1000}
    assert "k0001" in keys_1000
    assert "k0520" in keys_1000

    # Offset/limit pagination walks all 520 unique records cleanly
    seen_ids: list[str] = []
    for off in range(0, total, 100):
        page = storage.list_project_papers(pid, limit=100, offset=off)
        seen_ids.extend(p["id"] for p in page)
    assert len(seen_ids) == total
    assert len(set(seen_ids)) == total

    # lit_library helpers expose full traversal + pagination with total_count
    all_lib = lit_library.list_all_library_papers(pid, batch_size=150)
    assert len(all_lib) == total

    paged = lit_library.list_library_papers(pid, limit=50, offset=500)
    assert len(paged["papers"]) == 20
    assert paged["total_count"] == total
    assert paged["total"] == total
    assert paged["has_more"] is False
    assert paged["stats"]["total"] == total
    assert paged["stats"]["with_abstract"] == total
    assert paged["stats"]["with_fulltext"] == total

    # Paper citing oldest entry k0001 + newest entry k0520 has ZERO unmapped_in_project_papers warning
    paper = storage.create_paper_project(project_id=pid, title="520-Scale Manuscript")
    storage.update_paper_project(
        paper["id"],
        manuscript_tex=(
            "\\begin{document}\n"
            "Foundational work \\cite{k0001} and recent advance \\cite{k0520}.\n"
            "\\end{document}\n"
        ),
        references_bib=(
            "@article{k0001, title={Catalytic Study 0001}, author={Author0001, Lab}, year={2026}, doi={10.1000/r9d.520.0001}}\n"
            "@article{k0520, title={Catalytic Study 0520}, author={Author0520, Lab}, year={2026}, doi={10.1000/r9d.520.0520}}\n"
        ),
    )
    qg = quality_gate.run_paper_quality_gate(paper["id"], project_id=pid)
    dangling = next(c for c in qg["checks"] if c["code"] == "dangling_citations")
    assert dangling["severity"] == "pass"
    assert dangling["items"] == []

    # REST pagination route returns exact slice + total_count
    with TestClient(app) as client:
        r_page1 = client.get(f"/api/projects/{pid}/library/papers", params={"limit": 50, "offset": 450})
        assert r_page1.status_code == 200
        d1 = r_page1.json()
        assert len(d1["papers"]) == 50
        assert d1["total_count"] == total
        assert d1["has_more"] is True

        r_page2 = client.get(f"/api/projects/{pid}/library/papers", params={"limit": 50, "offset": 500})
        assert r_page2.status_code == 200
        d2 = r_page2.json()
        assert len(d2["papers"]) == 20
        assert d2["total_count"] == total
        assert d2["has_more"] is False


# ---------------------------------------------------------------------------
# 4. Real paper_studio DOCX OMML & Submission ZIP export_audit_manifest.json
# ---------------------------------------------------------------------------

def test_05_paper_studio_docx_omml_and_zip_manifest(
    r9d_env,
    caplog: pytest.LogCaptureFixture,
) -> None:
    proj = _make_project(r9d_env["tmp_path"], "OMML Export Proj")
    pid = proj["id"]
    paper = storage.create_paper_project(project_id=pid, title="Native OMML Manuscript", two_column=True)
    paper_cwd = Path(paper["cwd"])

    fig_rel = "figures/fig_omml.png"
    _save_png(paper_cwd / fig_rel, width_px=1200, height_px=900, dpi=300)
    storage.create_paper_figure(
        paper_id=paper["id"],
        label="fig:omml",
        title="OMML Kinetics",
        file_path=fig_rel,
        layout_span="single",
    )

    deep_invalid = "{" * 120 + "x" + "}" * 120
    tex = rf"""\documentclass[11pt]{{article}}
\title{{Native Word OMML Formula Export Verification}}
\author{{Alice Lin and Bob Wang}}
\begin{{document}}
\maketitle

\section{{Kinetic Analysis}}
Inline dollar rate $k_{{obs}} = \frac{{a}}{{b}} + x^2$ and inline paren \(E = m c^2\), with cost \$50 ($5 and $10) preserved.

Block dollar quadratic formula:
$$\frac{{-b \pm \sqrt{{b^2 - 4ac}}}}{{2a}}$$

Block bracket summation:
\[\sum_{{i=1}}^{{n}} x_i^2\]

Equation environment:
\begin{{equation}}
\label{{eq:rate}}
\frac{{dC}}{{dt}} = -k_{{obs}} \cdot C^2
\end{{equation}}

Pathological deep nesting fallback: ${deep_invalid}$ remains readable without crashing.

\begin{{figure}}[t]
  \centering
  \includegraphics[width=0.95\linewidth]{{{fig_rel}}}
  \caption{{Rate fit showing $R^2 = 0.998$ for Fe-N$_4$.}}
  \label{{fig:omml}}
\end{{figure}}

\end{{document}}
"""
    storage.update_paper_project(paper["id"], manuscript_tex=tex)
    fresh_paper = storage.get_paper_project(paper["id"])
    assert fresh_paper is not None

    with caplog.at_level(logging.WARNING):
        docx_bytes = paper_studio.export_paper_docx(fresh_paper)

    assert docx_bytes[:2] == b"PK"
    assert any("OMML" in rec.getMessage() for rec in caplog.records), "Expected warning for deep-nesting fallback"

    with zipfile.ZipFile(io.BytesIO(docx_bytes), "r") as zf:
        assert "word/document.xml" in zf.namelist()
        doc_xml_str = zf.read("word/document.xml").decode("utf-8")

    root = ET.fromstring(doc_xml_str)
    omaths = root.findall(f".//{{{M_NS}}}oMath")
    omath_paras = root.findall(f".//{{{M_NS}}}oMathPara")
    fracs = root.findall(f".//{{{M_NS}}}f")
    sups = root.findall(f".//{{{M_NS}}}sSup")
    rads = root.findall(f".//{{{M_NS}}}rad")
    narys = root.findall(f".//{{{M_NS}}}nary")

    assert len(omaths) >= 6
    assert len(omath_paras) >= 3
    assert len(fracs) >= 3
    assert len(sups) >= 4
    assert len(rads) >= 1
    assert len(narys) >= 1

    # Currency prose preserved cleanly as regular Word text without raw LaTeX leaks
    W_NS = omml_math.WORD_NS
    word_text = "".join((t.text or "") for t in root.findall(f".//{{{W_NS}}}t"))
    assert "$50" in word_text
    assert "\\frac" not in word_text
    assert "\\begin{equation}" not in word_text
    assert "\\label{" not in word_text

    # Submission ZIP includes sanitized export_audit_manifest.json with zero host paths
    zip_bytes = paper_studio.build_submission_zip(fresh_paper)
    with zipfile.ZipFile(io.BytesIO(zip_bytes), "r") as zf:
        names = set(zf.namelist())
        assert "main.tex" in names
        assert "export_audit_manifest.json" in names
        manifest_raw = zf.read("export_audit_manifest.json").decode("utf-8")

    assert str(paper_cwd) not in manifest_raw
    assert str(r9d_env["tmp_path"]) not in manifest_raw
    manifest_obj = json.loads(manifest_raw)
    assert manifest_obj["format"] == "probelab-export-audit-manifest"
    assert manifest_obj["paper_id"] == fresh_paper["id"]
    assert manifest_obj["file_hashes"][fig_rel] == hashlib.sha256((paper_cwd / fig_rel).read_bytes()).hexdigest()


# ---------------------------------------------------------------------------
# 5. End-to-End app.main:app HTTP Integration Tests
# ---------------------------------------------------------------------------

def test_06_main_app_e2e_meta_stats_repro_export_readiness_and_overflow_400(
    r9d_env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proj_a = _make_project(r9d_env["tmp_path"], "E2E Proj A")
    proj_b = _make_project(r9d_env["tmp_path"], "E2E Proj B")
    pid_a = proj_a["id"]
    pid_b = proj_b["id"]

    paper = storage.create_paper_project(project_id=pid_a, title="E2E Export Gate Paper", two_column=True)
    paper_cwd = Path(paper["cwd"])
    fig_rel = "figures/fig_e2e.png"
    _save_png(paper_cwd / fig_rel, width_px=1200, height_px=900, dpi=300)
    fig = storage.create_paper_figure(
        paper_id=paper["id"],
        label="fig:e2e",
        title="E2E Panel",
        file_path=fig_rel,
        layout_span="single",
    )
    storage.update_paper_project(
        paper["id"],
        manuscript_tex=(
            "\\begin{document}\n"
            "As shown in Fig.~\\ref{fig:e2e}, $k_1 = \\frac{1}{2} x^2$.\n"
            "\\end{document}\n"
        ),
    )

    with TestClient(app) as client:
        # 1) GET /api/meta advertises all 5 Round 9 capability flags
        meta_resp = client.get("/api/meta")
        assert meta_resp.status_code == 200
        caps = meta_resp.json()["capabilities"]
        for cap_key in (
            "r9_advanced_stats",
            "r9_repro_bundle",
            "r9_omml_docx",
            "r9_export_gate",
            "r9_library_pagination",
        ):
            assert caps.get(cap_key) is True, f"Missing /api/meta capability {cap_key}"

        # 2) POST /api/stats/advanced (Dunnett's test) persisted under proj_a
        adv_payload = {
            "method": "dunnett",
            "project_id": pid_a,
            "dataset_label": "Catalyst Dose Comparison",
            "data": {
                "control": [10.1, 10.4, 9.8, 10.2, 10.0],
                "treatments": {
                    "Fe-N4-1mg": [14.2, 14.8, 13.9, 14.5, 14.1],
                    "Fe-N4-5mg": [18.5, 19.1, 18.2, 18.9, 18.7],
                },
            },
            "options": {"alpha": 0.05},
        }
        adv_resp = client.post("/api/stats/advanced", json=adv_payload)
        assert adv_resp.status_code == 200, adv_resp.text
        adv_data = adv_resp.json()
        assert adv_data["method"] == "dunnett"
        assert adv_data["persisted"] is True
        run_id = adv_data["analysis_run_id"]
        assert run_id

        # 3) POST /api/stats/repro-bundle streams a complete Python+R reproducible ZIP
        rb_post = client.post(
            "/api/stats/repro-bundle",
            json={
                "method": "dunnett",
                "data": adv_payload["data"],
                "options": adv_payload["options"],
                "result": adv_data,
                "run_id": run_id,
                "dataset_label": "Catalyst Dose Comparison",
            },
        )
        assert rb_post.status_code == 200, rb_post.text
        assert "application/zip" in rb_post.headers.get("content-type", "")
        with zipfile.ZipFile(io.BytesIO(rb_post.content), "r") as zf:
            znames = set(zf.namelist())
            assert "reproduce.py" in znames
            assert "reproduce.R" in znames
            assert "data.csv" in znames
            assert "manifest.json" in znames

        # 4) GET /api/projects/{pid}/analysis-runs/{rid}/repro-bundle (owner 200, cross-project 403, missing 404)
        rb_get_ok = client.get(f"/api/projects/{pid_a}/analysis-runs/{run_id}/repro-bundle")
        assert rb_get_ok.status_code == 200, rb_get_ok.text
        assert rb_get_ok.content[:2] == b"PK"

        rb_get_idor = client.get(f"/api/projects/{pid_b}/analysis-runs/{run_id}/repro-bundle")
        assert rb_get_idor.status_code == 403

        rb_get_missing = client.get(f"/api/projects/{pid_a}/analysis-runs/nonexistent_run/repro-bundle")
        assert rb_get_missing.status_code == 404

        # 5) GET /api/papers/{paper_id}/export-readiness (200, 404, 403, and stale lineage blocking)
        er_ok = client.get(
            f"/api/papers/{paper['id']}/export-readiness",
            params={"project_id": pid_a, "export_format": "docx"},
        )
        assert er_ok.status_code == 200, er_ok.text
        er_data = er_ok.json()
        assert er_data["verdict"] == "pass"
        assert er_data["ready_for_export"] is True
        assert len(er_data["figure_dpi_checks"]) == 1
        assert er_data["figure_dpi_checks"][0]["status"] == "pass"
        assert er_data["lineage_status"]["status"] == "clean"
        assert any(c["code"] == "stale_lineage" for c in er_data["checks"])
        assert "quality_gate" in er_data
        assert er_data["export_audit_manifest"]["format"] == "probelab-export-audit-manifest"

        # Record lineage edge & mutate upstream analysis_run -> readiness gate blocks export
        edge = analysis_lineage.record_lineage_edge(
            project_id=pid_a,
            source_kind="analysis_run",
            source_id=run_id,
            source_label="Catalyst Dose Comparison",
            target_kind="paper_figure",
            target_id=fig["id"],
            target_label="fig:e2e",
        )
        with storage.get_conn() as conn:
            conn.execute("UPDATE analysis_runs SET data_sha256 = ? WHERE id = ?", ("f" * 64, run_id))

        er_stale = client.get(f"/api/papers/{paper['id']}/export-readiness", params={"project_id": pid_a})
        assert er_stale.status_code == 200
        assert er_stale.json()["verdict"] == "block"
        assert er_stale.json()["ready_for_export"] is False
        assert er_stale.json()["lineage_status"]["paper_stale_count"] == 1

        # Acknowledge stale edge -> readiness passes again
        ack_resp = client.post(f"/api/projects/{pid_a}/lineage/{edge['id']}/ack")
        assert ack_resp.status_code == 200
        er_acked = client.get(f"/api/papers/{paper['id']}/export-readiness", params={"project_id": pid_a})
        assert er_acked.status_code == 200
        assert er_acked.json()["verdict"] == "pass"

        # Ownership & existence checks: missing paper -> 404, missing project -> 404, cross-project -> 403
        assert client.get("/api/papers/paper_does_not_exist/export-readiness").status_code == 404
        assert (
            client.get(
                f"/api/papers/{paper['id']}/export-readiness",
                params={"project_id": "proj_does_not_exist"},
            ).status_code
            == 404
        )
        assert (
            client.get(
                f"/api/papers/{paper['id']}/export-readiness",
                params={"project_id": pid_b},
            ).status_code
            == 403
        )

        # Also verify HTTP /export-docx produces native OMML & /export-zip includes manifest
        docx_http = client.post(f"/api/papers/{paper['id']}/export-docx")
        assert docx_http.status_code == 200
        with zipfile.ZipFile(io.BytesIO(docx_http.content), "r") as zf:
            http_root = ET.fromstring(zf.read("word/document.xml"))
        assert len(http_root.findall(f".//{{{M_NS}}}oMath")) >= 1

        zip_http = client.get(f"/api/papers/{paper['id']}/export-zip")
        assert zip_http.status_code == 200
        with zipfile.ZipFile(io.BytesIO(zip_http.content), "r") as zf:
            assert "export_audit_manifest.json" in zf.namelist()

        # 6) POST /api/figures/export-png handles OverflowError & FloatingPointError as HTTP 400
        valid_spec = {
            "figure_type": "scatter_fit",
            "title": "Overflow Guard",
            "data": {"x": [1.0, 2.0, 3.0], "y": [1.0, 2.0, 3.0]},
        }

        def _raise_overflow(_spec: Any, dpi: int = 300) -> bytes:
            raise OverflowError("float overflow in axis limits")

        monkeypatch.setattr(pub_figure, "render_png_preview_bytes", _raise_overflow)
        ov_resp = client.post("/api/figures/export-png", json={"spec": valid_spec, "dpi": 300})
        assert ov_resp.status_code == 400, ov_resp.text
        assert "溢出" in ov_resp.json()["detail"]

        def _raise_fp(_spec: Any, dpi: int = 300) -> bytes:
            raise FloatingPointError("invalid floating-point operation")

        monkeypatch.setattr(pub_figure, "render_png_preview_bytes", _raise_fp)
        fp_resp = client.post("/api/figures/export-png", json={"spec": valid_spec, "dpi": 300})
        assert fp_resp.status_code == 400, fp_resp.text
        assert "溢出" in fp_resp.json()["detail"]


def test_07_ingest_local_pdf_timeout_raises_clear_value_error(
    r9d_env,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Hanging PDF extraction must time out cleanly via PDF_PARSE_TIMEOUT_SEC with ValueError."""
    proj = _make_project(r9d_env["tmp_path"], "PDF Timeout Guard")
    pid = proj["id"]
    release = threading.Event()
    started = threading.Event()

    def _hanging_extract(_raw: bytes):
        started.set()
        release.wait(timeout=2.0)
        return [{"page_number": 1, "text": "never reached"}], {"title": "Stuck"}

    monkeypatch.setattr(lit_library, "PDF_PARSE_TIMEOUT_SEC", 0.05)
    monkeypatch.setattr(lit_library, "_extract_pdf_pages", _hanging_extract)

    try:
        with pytest.raises(ValueError, match="PDF 解析超时，请检查文件是否损坏或页流异常。"):
            asyncio.run(
                lit_library.ingest_local_pdf(
                    pid,
                    b"%PDF-1.7\n% synthetic hanging pdf\n%%EOF\n",
                    filename="hanging.pdf",
                )
            )
    finally:
        release.set()

    assert started.is_set()
    assert storage.count_project_papers(pid) == 0
